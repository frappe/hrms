import "./index.css";

import { createApp } from "vue";
import router from "./router";
import App from "./App.vue";
import { translationPlugin } from "./plugins/translation";

import { Button, setConfig, frappeRequest, resourcesPlugin } from "frappe-ui";

const app = createApp(App);

setConfig("resourceFetcher", frappeRequest);

app.use(router);
app.use(resourcesPlugin);
app.use(translationPlugin);

app.component("Button", Button);
translationPlugin.isReady().then(() => app.mount("#app"));
