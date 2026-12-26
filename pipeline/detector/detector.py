"""감지 본체: events.collab -> (판정) -> gaps.events

흐름
  1. occurred_at으로 이벤트 시간·워터마크를 붙인다
  2. dedup_key로 중복을 버린다 (키별 상태, 7일 TTL)
  3. Route: 이벤트마다 슬롯 키를 붙인다 (gap_logic.py 위쪽 설명)
       mr:{project}:{mr_iid}  MR 이벤트·MR 코멘트·MR을 가리키는 MM 글 -> review·comment·merge·mm
       br:{project}:{branch}  브랜치 push·그 브랜치의 MR 이벤트 -> change
       is:{project}:{issue}   이슈 이벤트·이슈 코멘트·이슈를 가리키는 MM 글 -> unassigned·issue·mm
  4. 슬롯별 Detector가 항목 상태·타이머를 들고 판정한다
     판정 내용은 gap_logic.py, 여기는 상태 저장·타이머·입출력만 한다
  5. 바뀐 항목을 DB(items·item_recipients·item_commits)에 쓰고, 받은 id를 메시지에 채운다
  6. 정체 생김·닫힘 메시지를 gaps.events로 보낸다
  (2번 뒤에서 이벤트 원본도 events 테이블에 쌓는다. tick은 빼고)
  (events에 쌓은 뒤 갈래 하나가 더 있다: DocBuilder가 논의 문서(docs)를 갱신하고 키워드·임베딩을 붙인다. docs.py)

재시작 복구 (DB가 있을 때)
  detector-submit이 잡을 새로 올리면 Kafka 오프셋은 이어 읽지만 Flink 상태(대기 항목·타이머)는 비어 있다.
  그래서 Route가 시작할 때 DB에서 대기·정체 항목을 읽어, 첫 이벤트보다 먼저 "restore" 메시지로 각 슬롯에 보낸다.
  Detector는 상태에 없는 것만 넣고, 대기 항목은 타이머를 다시 건다 (마감이 이미 지났으면 다음 워터마크에 바로 정체).
  정체였던 항목은 타이머가 없어서 gap_opened를 다시 보내지 않는다.
  체크포인트에서 복구할 때도 같은 메시지가 오지만, 상태에 이미 있는 항목은 건너뛰어서 문제없다.

설정(팀원·규칙·기준값)은 DB에서 읽고 60초마다 다시 읽는다. POSTGRES_HOST가 없으면
config/*.json을 읽고 DB 쓰기도 안 한다 (store.py).

12/14 컨벤션 기준으로 다시 짰다 (정체 시나리오 1~6 + 변경). 변경(추측)·받아감은 없다.

실행:
  로컬(Kafka 없이):  python detector.py --mode local --input ../../samples/detector_events.jsonl --config ../../config
  Kafka:            flink run -d -py /opt/flink/usrlib/detector.py --mode kafka
"""

import argparse
import json
import os
from pathlib import Path

from pyflink.common import Duration, Types, WatermarkStrategy
from pyflink.common.serialization import SimpleStringSchema
from pyflink.common.time import Time
from pyflink.common.watermark_strategy import TimestampAssigner
from pyflink.datastream import RuntimeExecutionMode, StreamExecutionEnvironment
from pyflink.datastream.functions import FlatMapFunction, KeyedProcessFunction
from pyflink.datastream.state import MapStateDescriptor, StateTtlConfig, ValueStateDescriptor

import docs
import gap_logic as gl
import store

CONFIG_DIR = os.getenv("CONFIG_DIR", "/config")
MR_EVENTS = {"mr_opened", "mr_updated", "mr_approved", "mr_unapproved", "mr_merged", "mr_closed"}


class OccurredAtAssigner(TimestampAssigner):
    """판정 시각 = occurred_at. 리플레이를 몇 초 만에 돌려도 '2시간 뒤'가 맞게 나온다."""

    def extract_timestamp(self, value, record_timestamp):
        try:
            return gl.to_ms(json.loads(value)["occurred_at"])
        except Exception:
            return record_timestamp


class Dedup(KeyedProcessFunction):
    """key = dedup_key. 처음 본 것만 통과. 웹훅 재전송·리플레이 중복을 여기서 버린다."""

    def open(self, ctx):
        desc = ValueStateDescriptor("seen", Types.BOOLEAN())
        desc.enable_time_to_live(StateTtlConfig.new_builder(Time.days(7)).build())
        self.seen = ctx.get_state(desc)

    def process_element(self, value, ctx):
        if self.seen.value():
            return
        self.seen.update(True)
        yield value


class EventStore(FlatMapFunction):
    """중복이 빠진 이벤트를 events 테이블에 쌓고 그대로 넘긴다 (대시보드 타임라인·디버깅용 원본).
    DB가 없으면 그냥 넘기기만 한다."""

    def __init__(self, config_dir):
        self.config_dir = config_dir

    def open(self, runtime_context):
        self.config = store.Config(self.config_dir)

    def flat_map(self, value):
        if self.config.store:
            self.config.store.insert_event(json.loads(value), self.config.get())
        yield value


class DocBuilder(FlatMapFunction):
    """events에 저장된 이벤트로 논의 문서(docs)를 다시 만든다 (명세 F1302·F1303). 판정과는 다른 갈래라
    여기서 실패해도 감지는 계속된다. 키워드(ES nori)·임베딩(GMS)이 실패해도 문서는 저장된다 (docs.py)."""

    def __init__(self, config_dir):
        self.config_dir = config_dir

    def open(self, runtime_context):
        self.docs = docs.DocStore(store.dsn_from_env()) if store.dsn_from_env() else None

    def flat_map(self, value):
        if self.docs is not None:
            try:
                for key in self.docs.keys_for_event(json.loads(value)):  # 커밋이면 그 브랜치의 MR 문서
                    self.docs.process(key)
            except Exception as ex:  # 문서는 다음 이벤트나 docs.py --rebuild로 다시 만들 수 있다
                print(f"docs: 실패: {ex}")
        yield from ()


class Route(FlatMapFunction):
    """이벤트에 슬롯 키를 붙인다. 이벤트 하나가 여러 슬롯으로 갈 수 있다 (MR 이벤트 -> mr + br).
    tick과 판정에 안 쓰는 이벤트는 여기서 버린다 (워터마크는 이미 앞에서 밀었다)."""

    def __init__(self, config_dir):
        self.config_dir = config_dir

    def open(self, runtime_context):
        self.config = store.Config(self.config_dir)
        # 잡 시작 시 한 번: DB의 열린 항목을 슬롯 상태로 되돌릴 메시지 (DB가 없으면 빈 목록)
        self.restore = self.config.store.load_open_items(self.config.get()) if self.config.store else []
        # change 항목의 버튼은 브랜치 슬롯으로 가야 해서 MR 번호 -> 브랜치를 기억한다 (복구 항목에서도 채움)
        self.mr_branch = {(r["item"]["item_key"].split(":")[1], r["item"]["target"]["mr_iid"]):
                          r["item"]["target"]["branch"] for r in self.restore
                          if r["item"]["target"].get("mr_iid") and r["item"]["target"].get("branch")}
        print(f"restore: DB에서 항목 {len(self.restore)}개를 슬롯으로 되돌림")

    def _out(self, slot, kind, e, **extra):
        return json.dumps({"slot": slot, "kind": kind, "event": e, **extra}, ensure_ascii=False)

    def flat_map(self, value):
        if self.restore:  # 첫 이벤트보다 먼저 보내야 같은 슬롯에서 순서가 지켜진다 (병렬도 1)
            for r in self.restore:
                yield json.dumps({**r, "kind": "restore"}, ensure_ascii=False)
            self.restore = []
        e = json.loads(value)
        et, p = e["event_type"], e["project_id"]
        d, refs = e.get("data") or {}, e.get("refs") or {}

        if et == "commit":
            branch = refs.get("branch")
            if branch and branch not in gl.SKIP_BRANCHES and (e.get("actor") or {}).get("member_id") is not None:
                yield self._out(gl.branch_slot(p, branch), "push", e)
        elif et in MR_EVENTS:
            yield self._out(gl.mr_slot(p, d["iid"]), "mr", e)
            if d.get("source_branch"):
                self.mr_branch[(str(p), d["iid"])] = d["source_branch"]
                yield self._out(gl.branch_slot(p, d["source_branch"]), "branch_mr", e)
        elif et in ("note_created", "note_updated"):  # 12/20: 고친 코멘트도 같은 슬롯으로 (v2.4)
            if d.get("noteable_type") == "MergeRequest":
                yield self._out(gl.mr_slot(p, d["noteable_iid"]), "mr_note", e)
            elif d.get("noteable_type") == "Issue":
                yield self._out(gl.issue_slot(p, d["noteable_iid"]), "issue_note", e)
        elif et == "issue_changed":
            yield self._out(gl.issue_slot(p, d["iid"]), "issue", e)
        elif et == "mm_message" and d.get("mentions"):
            for iid in d.get("mr_iids") or []:
                yield self._out(gl.mr_slot(p, iid), "mm", e, target_kind="mr", target_iid=iid)
            for iid in d.get("issue_iids") or []:
                yield self._out(gl.issue_slot(p, iid), "mm", e, target_kind="issue", target_iid=iid)
        elif et == "item_action":
            key = d.get("item_key") or ""
            slot = gl.slot_of_key(key, lambda iid: self.mr_branch.get((key.split(":")[1], iid)))
            if slot:
                yield self._out(slot, "action", e)


class Detector(KeyedProcessFunction):
    """key = 슬롯. 상태: 슬롯 안의 항목들 (MapState item_key -> 항목 JSON, 메모는 "_aux")."""

    def __init__(self, config_dir):
        self.config_dir = config_dir

    def open(self, ctx):
        self.config = store.Config(self.config_dir)
        self._refresh()
        self.items = ctx.get_map_state(
            MapStateDescriptor("open_items", Types.STRING(), Types.STRING()))

    def _refresh(self):
        """설정 화면에서 바꾼 값은 다음 이벤트부터 적용된다. 이미 만들어진 항목의 마감은 그대로."""
        cfg = self.config.get()
        if cfg is not getattr(self, "cfg", None):  # 설정을 다시 읽었을 때만 프로젝트별 팀원 표를 새로 만든다
            self.by_project = {}
        self.cfg = cfg
        self.members = self.cfg["members"]
        self.rules = self.cfg["rules"]
        t = self.cfg["thresholds"]
        self.waits = {k: t.get(f"{k}_wait_minutes", v) for k, v in gl.DEFAULT_WAIT_MIN.items()}

    def members_for(self, project_id):
        """그 프로젝트 팀원만, 역할은 그 프로젝트에서의 역할로 (v0.4, store.members_for)."""
        if project_id not in self.by_project:
            self.by_project[project_id] = store.members_for(self.cfg, project_id)
        return self.by_project[project_id]

    def _load(self):
        """상태의 항목들과, 바뀐 것을 찾으려고 원래 JSON 문자열도 같이 돌려준다."""
        raw = dict(self.items.items())
        return {k: json.loads(v) for k, v in raw.items()}, raw

    def _save(self, raw_before, items):
        for k in raw_before.keys() - items.keys():  # 닫혀서 빠진 항목
            self.items.remove(k)
        changed = []
        for k, v in items.items():
            s = json.dumps(v, ensure_ascii=False)
            if s != raw_before.get(k):
                self.items.put(k, s)
                if k != gl.AUX:
                    changed.append(v)
        return changed

    def _emit(self, raw_before, items, res, ctx):
        changed = self._save(raw_before, items)
        if self.config.store:
            # 새로 생기거나 바뀐 항목 + 닫혀서 상태에서 빠진 항목을 DB에 쓴다.
            # 메시지를 보내기 '전에' 써야 item.id를 채워서 보낼 수 있다
            touched = {i["item_key"]: i for i in changed + res.closed}
            ids = self.config.store.upsert_items(list(touched.values()), self.cfg)
            store.fill_item_ids(res.messages, ids)
        for t in res.add_timers:
            ctx.timer_service().register_event_time_timer(t)
        for m in res.messages:
            yield json.dumps(m, ensure_ascii=False)

    def process_element(self, value, ctx):
        self._refresh()
        msg = json.loads(value)
        items, raw = self._load()
        if msg["kind"] == "restore":
            self._restore(msg, items, raw, ctx)
            return
        kind, w = msg["kind"], self.waits
        # 그 프로젝트 기준으로: 다른 프로젝트 사람은 봇처럼, 역할은 그 프로젝트에서의 역할 (v0.4)
        e = store.project_view(msg["event"], self.cfg)
        m = self.members_for(e["project_id"])
        if kind == "push":
            res = gl.on_push(items, e, m, self.rules, w)
        elif kind == "branch_mr":
            res = gl.on_branch_mr(items, e, m, self.rules, w)
        elif kind == "mr":
            res = gl.on_mr_event(items, e, m, w)
        elif kind == "mr_note":
            res = gl.on_mr_note(items, e, m, w)
        elif kind == "issue":
            res = gl.on_issue_event(items, e, m, w)
        elif kind == "issue_note":
            res = gl.on_issue_note(items, e, m, w)
        elif kind == "mm":
            res = gl.on_mm(items, e, m, w, msg["target_kind"], msg["target_iid"])
        elif kind == "action":
            res = gl.on_action(items, e, m)
        else:
            return
        yield from self._emit(raw, items, res, ctx)

    def _restore(self, msg, items, raw, ctx):
        """DB에 남은 항목을 상태로 되돌린다. 상태에 이미 있으면(체크포인트 복구) 건너뛴다. DB에는 다시 안 쓴다."""
        item = msg["item"]
        if item["item_key"] in items:
            return
        items[item["item_key"]] = item
        self._save(raw, items)
        if item["status"] == "waiting":
            ctx.timer_service().register_event_time_timer(item["due_at"])

    def on_timer(self, timestamp, ctx):
        self._refresh()
        items, raw = self._load()
        res = gl.on_timer(items, timestamp)
        yield from self._emit(raw, items, res, ctx)


def watermarks():
    # PyFlink는 from_source()에 넘긴 Python TimestampAssigner를 무시하고, with_idleness()를
    # 붙이면 assigner가 떨어져 나간다(12/4 PoC). 그래서 소스 뒤에서 따로 붙인다.
    return (WatermarkStrategy
            .for_bounded_out_of_orderness(Duration.of_seconds(30))
            .with_timestamp_assigner(OccurredAtAssigner()))


def build(stream, config_dir):
    stored = (stream
              .key_by(lambda s: json.loads(s)["dedup_key"], key_type=Types.STRING())
              .process(Dedup(), output_type=Types.STRING())
              .flat_map(EventStore(config_dir), output_type=Types.STRING()))
    # 갈래 1: 논의 문서. 아무것도 내보내지 않지만 그래프에 남도록 print 싱크를 붙인다
    stored.flat_map(DocBuilder(config_dir), output_type=Types.STRING()).name("docs").print()
    # 갈래 2: 판정
    return (stored
            .flat_map(Route(config_dir), output_type=Types.STRING())
            .key_by(lambda s: json.loads(s)["slot"], key_type=Types.STRING())
            .process(Detector(config_dir), output_type=Types.STRING()))


def new_env():
    env = StreamExecutionEnvironment.get_execution_environment()
    env.set_parallelism(1)
    # 판정 로직 파일을 TaskManager의 파이썬 워커에도 같이 보낸다
    for name in ("gap_logic.py", "store.py", "docs.py"):
        env.add_python_file(str(Path(__file__).with_name(name)))
    return env


def run_local(path, config_dir):
    env = new_env()
    env.set_runtime_mode(RuntimeExecutionMode.STREAMING)
    with open(path, encoding="utf-8") as f:
        lines = [ln.split("|", 1)[1].strip() for ln in f if ln.strip() and not ln.startswith("#")]
    src = env.from_collection(lines, type_info=Types.STRING()).assign_timestamps_and_watermarks(watermarks())
    build(src, config_dir).print()
    env.execute("detector-local")


def run_kafka(bootstrap, config_dir):
    from pyflink.datastream.connectors.base import DeliveryGuarantee
    from pyflink.datastream.connectors.kafka import (
        KafkaOffsetResetStrategy, KafkaOffsetsInitializer, KafkaRecordSerializationSchema,
        KafkaSink, KafkaSource)

    env = new_env()
    env.enable_checkpointing(60_000)  # 상태·타이머·오프셋을 60초마다 저장

    source = (KafkaSource.builder()
              .set_bootstrap_servers(bootstrap)
              .set_topics("events.collab")
              .set_group_id("cg-detector")
              .set_starting_offsets(KafkaOffsetsInitializer.committed_offsets(
                  KafkaOffsetResetStrategy.EARLIEST))
              .set_value_only_deserializer(SimpleStringSchema())
              .build())
    # gaps.events는 파티션 1개라 키 없이도 정체 생김 -> 닫힘 순서가 지켜진다
    sink = (KafkaSink.builder()
            .set_bootstrap_servers(bootstrap)
            .set_record_serializer(KafkaRecordSerializationSchema.builder()
                                   .set_topic("gaps.events")
                                   .set_value_serialization_schema(SimpleStringSchema())
                                   .build())
            .set_delivery_guarantee(DeliveryGuarantee.AT_LEAST_ONCE)
            .build())

    src = (env.from_source(source, WatermarkStrategy.no_watermarks(), "events.collab")
              .assign_timestamps_and_watermarks(watermarks()))
    out = build(src, config_dir)
    out.print()
    out.sink_to(sink)
    env.execute("detector")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["local", "kafka"], default="local")
    p.add_argument("--input", default="../../samples/detector_events.jsonl")
    p.add_argument("--config", default=CONFIG_DIR)
    p.add_argument("--bootstrap", default="kafka:9092")
    a = p.parse_args()
    if a.mode == "local":
        run_local(a.input, a.config)
    else:
        run_kafka(a.bootstrap, a.config)
