import { createRouter, createWebHistory } from 'vue-router'
import Landing from './views/Landing.vue'
import Login from './views/Login.vue'
import AppShell from './layouts/AppShell.vue'
import MyItems from './views/MyItems.vue'
import ItemDetail from './views/ItemDetail.vue'
import TeamItems from './views/TeamItems.vue'
import Settings from './views/Settings.vue'
import MrWriter from './views/MrWriter.vue'
import NotFound from './views/NotFound.vue'
import Guide from './views/Guide.vue'
import Convention from './views/Convention.vue'

const router = createRouter({
  history: createWebHistory(),
  // 다른 화면으로 가면 맨 위로. 같은 화면에서 주소의 ?탭·정렬·종류만 바뀌면 그 자리에 둔다 (12/21, 가이드 카드·현황 탭)
  scrollBehavior: (to, from, saved) => saved || (to.path === from.path ? false : { top: 0 }),
  routes: [
    { path: '/', component: Landing, meta: { title: '' } },
    { path: '/login', component: Login, meta: { title: '로그인' } },
    { path: '/guide', component: Guide, meta: { title: '가이드' } }, // 12/21: 로그인 없이 보는 사용법
    { path: '/convention', component: Convention, meta: { title: '협업 컨벤션' } }, // 12/21: 팀이 지킬 GitLab·MM 약속
    {
      path: '/app',
      component: AppShell,
      children: [
        { path: '', component: MyItems, meta: { crumb: '나의 현황', title: '나의 현황' } },
        { path: 'team', component: TeamItems, meta: { crumb: '팀 현황', title: '팀 현황' } },
        { path: 'mr-writer', component: MrWriter, meta: { crumb: 'MR 메시지 작성', title: 'MR 메시지 작성' } },
        { path: 'settings', component: Settings, meta: { crumb: '설정', title: '설정' } },
        { path: 'guide', component: Guide, meta: { crumb: '가이드', title: '가이드' } }, // 사이드바에서 여는 가이드. /guide와 같은 화면이고 머리띠만 없다
        { path: 'convention', component: Convention, meta: { crumb: '팀 협업 컨벤션', title: '팀 협업 컨벤션' } }, // 사이드바에서 여는 컨벤션. /convention과 같은 내용
        { path: 'items/:id', component: ItemDetail, meta: { crumb: '항목 상세', title: '항목 상세' } },
      ],
    },
    // MM 알림의 dashboard_path(/items/{id})로 들어오는 경로
    { path: '/items/:id', redirect: (to) => `/app/items/${to.params.id}` },
    { path: '/:rest(.*)*', component: NotFound, meta: { title: '없는 페이지' } },
  ],
})

// 탭 제목: "나의 현황 · FlowLab". 상세 화면은 항목 제목을 불러온 뒤 setTitle로 바꾼다
export const setTitle = (t) => { document.title = t ? `${t} · FlowLab` : 'FlowLab' }
router.afterEach((to) => setTitle(to.meta.title))

export default router
