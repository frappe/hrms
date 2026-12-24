import { buildIslands } from "@framework/ui/vite/island";

await buildIslands({
  app: "hrms",
  root: import.meta.dirname,
  entries: {
    "hrms.checklist": "src/checklist.js",
    "hrms.employee_profile": "src/employee_profile.js",
    "hrms.hiring": "src/hiring.js",
    "hrms.organizational_chart": "src/organizational_chart.js",
    "hrms.upcoming_interviews": "src/upcoming_interviews.js",
    "hrms.needs_you": "src/needs_you.js",
  },
  production: process.argv.includes("--production"),
  watch: process.argv.includes("--watch"),
});
