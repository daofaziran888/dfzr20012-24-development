import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import VerificationView from '@/views/VerificationView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 模板核验凭据为专用工作台（批量预检 + 批次恢复 + 凭据消费），须排在动态模块路由前。
    { path: '/template_verification', name: 'template-verification', component: VerificationView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
