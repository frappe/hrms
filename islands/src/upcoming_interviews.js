import { mountVueIsland } from "@framework/ui/island";

import UpcomingInterviews from "./upcoming_interviews/UpcomingInterviews.vue";

export const mount = (el, context) =>
	mountVueIsland(el, { ...context, component: UpcomingInterviews });
