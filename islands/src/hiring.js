import { mountVueIsland } from "@framework/ui/island";
import { frappeRequest, setConfig } from "frappe-ui";

import Page from "./hiring/hiring.vue";

// frappe's activity timeline loads through frappe-ui resources, which call /api/method with this
setConfig("resourceFetcher", frappeRequest);

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
