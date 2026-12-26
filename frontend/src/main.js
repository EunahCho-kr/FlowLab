import { createApp } from 'vue'
import App from './App.vue'
import router from './router.js'
import '@fontsource-variable/geist-mono'
import 'pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css' // 제목 글씨체. 쓰는 글자 조각만 받는다
import '@sun-typeface/suit/fonts/variable/woff2/SUIT-Variable.css'  // 본문·UI 글꼴 SUIT (OFL-1.1)
import './style.css'

createApp(App).use(router).mount('#app')
