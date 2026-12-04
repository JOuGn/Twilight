import { createApp } from 'vue';
import { createPinia } from 'pinia';
import ElementPlus from 'element-plus';
import 'element-plus/dist/index.css';
import App from './App.vue';
import router from './router';
import './style.css';

// 规格书 §1：Vue 3 script setup + Pinia + Vue Router(history) + Element Plus。
// 骨架阶段仅完成装配；图表组件与联动（§6）在下一步接入。
const app = createApp(App);

app.use(createPinia());
app.use(router);
app.use(ElementPlus);

app.mount('#app');
