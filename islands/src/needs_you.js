import { mountVueIsland } from "@framework/ui/island";

import NeedsYou from "./needs_you/NeedsYou.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: NeedsYou });
