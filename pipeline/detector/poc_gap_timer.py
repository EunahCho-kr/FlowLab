"""PoC: PyFlink 2.2 + Kafka로 '대기 -> 정체 -> 해결' 판정이 되는지 확인한다.

실제 감지 로직의 축소판이다. 확인하려는 것:
  1. KafkaSource로 events.collab을 읽고 KafkaSink로 gaps.events에 쓴다
  2. dedup_key로 중복 이벤트를 버린다 (키별 상태 + TTL 7일)
  3. 이벤트 시간 타이머로 '기준 시간 안에 신호 없음'을 판정한다

PoC라서 단순화한 것 (실제 감지에서는 판정 규칙 탭을 따른다):
  - 항목 키 = commit_sha (실제는 항목 ID)
  - commit 이벤트가 오면 무조건 대기 항목을 만든다 (규칙 파일·제외 규칙 없음)
  - item_action 이벤트에 refs.commit_sha가 있으면 해결로 본다 (실제는 refs.item_id)

실행:
  로컬(Kafka 없이):  python poc_gap_timer.py --mode local --input ../../samples/poc_events.jsonl
  Kafka:            flink run -py /opt/flink/usrlib/poc_gap_timer.py --mode kafka
"""

import argparse
import json
from datetime import datetime, timezone

from pyflink.common import Duration, Types, WatermarkStrategy
from pyflink.common.serialization import SimpleStringSchema
from pyflink.common.time import Time
from pyflink.common.watermark_strategy import TimestampAssigner
from pyflink.datastream import RuntimeExecutionMode, StreamExecutionEnvironment
from pyflink.datastream.functions import KeyedProcessFunction
from pyflink.datastream.state import StateTtlConfig, ValueStateDescriptor

WAIT_MS = 2 * 60 * 60 * 1000  # 변경 대기 시간 2시간 (실제는 설정 테이블에서 읽음)


def to_ms(iso: str) -> int:
    """'2026-12-05T05:02:03Z' -> epoch milliseconds."""
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def to_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class OccurredAtAssigner(TimestampAssigner):
    """판정은 occurred_at(이벤트 시각) 기준. 리플레이를 빨리 돌려도 2시간 판정이 맞게 나온다."""

    def extract_timestamp(self, value, record_timestamp):
        try:
            return to_ms(json.loads(value)["occurred_at"])
        except Exception:
            return record_timestamp


class Dedup(KeyedProcessFunction):
    """key = dedup_key. 처음 본 것만 통과시킨다. 상태는 7일 뒤 사라진다."""

    def open(self, ctx):
        desc = ValueStateDescriptor("seen", Types.BOOLEAN())
        desc.enable_time_to_live(StateTtlConfig.new_builder(Time.days(7)).build())
        self.seen = ctx.get_state(desc)

    def process_element(self, value, ctx):
        if self.seen.value():
            return
        self.seen.update(True)
        yield value


class GapTimer(KeyedProcessFunction):
    """key = commit_sha. 상태: None -> waiting -> gap -> resolved."""

    def open(self, ctx):
        self.status = ctx.get_state(ValueStateDescriptor("status", Types.STRING()))
        self.deadline = ctx.get_state(ValueStateDescriptor("deadline", Types.LONG()))
        self.created = ctx.get_state(ValueStateDescriptor("created", Types.STRING()))

    def _msg(self, kind, key, at_ms, closed=None):
        return json.dumps({
            "schema_version": 1,
            "message_id": f"{kind}:{key}",
            "type": kind,
            "occurred_at": to_iso(at_ms),
            "item": {"id": key, "kind": "change", "changed_at": self.created.value()},
            "closed": closed,
        }, ensure_ascii=False)

    def process_element(self, value, ctx):
        e = json.loads(value)
        key = ctx.get_current_key()
        ts = ctx.timestamp()
        status = self.status.value()

        if e["event_type"] == "commit" and status is None:
            deadline = ts + WAIT_MS
            self.status.update("waiting")
            self.deadline.update(deadline)
            self.created.update(e["occurred_at"])
            ctx.timer_service().register_event_time_timer(deadline)
            return

        if e["event_type"] == "item_action" and status in ("waiting", "gap"):
            deadline = self.deadline.value()
            # 해결 신호가 마감 뒤 시각인데 아직 대기라면, 타이머가 늦게 울리는 중일 뿐이다.
            # 이벤트 시간 기준으로는 이미 정체였으므로 정체를 먼저 확정한다.
            if status == "waiting" and ts >= deadline:
                yield self._msg("gap_opened", key, deadline)
                status = "gap"
            ctx.timer_service().delete_event_time_timer(deadline)
            self.status.update("resolved")
            if status == "gap":  # 정체였던 항목만 닫힘 알림
                yield self._msg("gap_closed", key, ts, closed={
                    "status": "resolved", "method": "manual",
                    "signal": e["data"].get("action"),
                    "by": {"member_id": e["actor"]["member_id"]},
                })

    def on_timer(self, timestamp, ctx):
        if self.status.value() == "waiting":
            self.status.update("gap")
            yield self._msg("gap_opened", ctx.get_current_key(), timestamp)


def build(env, source_stream):
    keyed_events = (
        source_stream
        .key_by(lambda s: json.loads(s)["dedup_key"], key_type=Types.STRING())
        .process(Dedup(), output_type=Types.STRING())
        .filter(lambda s: (json.loads(s).get("refs") or {}).get("commit_sha") is not None)
        .key_by(lambda s: json.loads(s)["refs"]["commit_sha"], key_type=Types.STRING())
    )
    return keyed_events.process(GapTimer(), output_type=Types.STRING())


def watermarks():
    # 주의: PyFlink에서 Python TimestampAssigner는 from_source()에 넘기면 조용히 무시되고
    # (Java 쪽 전략만 넘어감), with_idleness()를 뒤에 붙여도 assigner가 떨어져 나간다.
    # 그래서 소스 뒤에서 assign_timestamps_and_watermarks()로 따로 붙인다.
    return (WatermarkStrategy
            .for_bounded_out_of_orderness(Duration.of_seconds(30))
            .with_timestamp_assigner(OccurredAtAssigner()))


def run_local(path):
    env = StreamExecutionEnvironment.get_execution_environment()
    env.set_parallelism(1)
    env.set_runtime_mode(RuntimeExecutionMode.STREAMING)
    with open(path, encoding="utf-8") as f:
        lines = [ln.split("|", 1)[1].strip() for ln in f if ln.strip()]
    src = env.from_collection(lines, type_info=Types.STRING()) \
             .assign_timestamps_and_watermarks(watermarks())
    build(env, src).print()
    env.execute("poc-gap-timer-local")


def run_kafka(bootstrap):
    from pyflink.datastream.connectors.base import DeliveryGuarantee
    from pyflink.datastream.connectors.kafka import (
        KafkaOffsetsInitializer, KafkaRecordSerializationSchema, KafkaSink, KafkaSource)

    env = StreamExecutionEnvironment.get_execution_environment()
    env.set_parallelism(1)
    env.enable_checkpointing(60_000)  # 60초마다 상태·타이머·오프셋 저장

    source = (KafkaSource.builder()
              .set_bootstrap_servers(bootstrap)
              .set_topics("events.collab")
              .set_group_id("cg-detector-poc")
              .set_starting_offsets(KafkaOffsetsInitializer.earliest())
              .set_value_only_deserializer(SimpleStringSchema())
              .build())
    sink = (KafkaSink.builder()
            .set_bootstrap_servers(bootstrap)
            .set_record_serializer(KafkaRecordSerializationSchema.builder()
                                   .set_topic("gaps.events")
                                   .set_value_serialization_schema(SimpleStringSchema())
                                   .build())
            .set_delivery_guarantee(DeliveryGuarantee.AT_LEAST_ONCE)
            .build())

    # 소스에서는 워터마크를 만들지 않고(Kafka 기록 시각은 판정 기준이 아님),
    # 바로 뒤에서 occurred_at으로 다시 찍는다. 병렬도 1이라 파티션 3개가 여기서 합쳐진다.
    src = (env.from_source(source, WatermarkStrategy.no_watermarks(), "events.collab")
              .assign_timestamps_and_watermarks(watermarks()))
    out = build(env, src)
    out.print()
    out.sink_to(sink)
    env.execute("poc-gap-timer-kafka")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["local", "kafka"], default="local")
    p.add_argument("--input", default="samples/poc_events.jsonl")
    p.add_argument("--bootstrap", default="kafka:9092")
    a = p.parse_args()
    run_local(a.input) if a.mode == "local" else run_kafka(a.bootstrap)
