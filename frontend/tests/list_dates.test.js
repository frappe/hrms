import assert from "node:assert/strict"
import { after, before, test } from "node:test"
import { fileURLToPath } from "node:url"
import { createServer } from "vite"

let server
let formatListDate
let formatListDateRange

before(async () => {
	server = await createServer({
		configFile: false,
		root: fileURLToPath(new URL("..", import.meta.url)),
		server: { middlewareMode: true },
		appType: "custom",
	})
	const dates = await server.ssrLoadModule("/src/utils/dayjs.js")
	formatListDate = dates.formatListDate
	formatListDateRange = dates.formatListDateRange
})

after(async () => {
	await server?.close()
})

test("request dates show the year only when it differs from the current year", () => {
	const year = new Date().getFullYear()

	assert.equal(formatListDate(`${year}-05-01`), "1 May")
	assert.equal(formatListDate(`${year - 1}-05-01`), `1 May ${year - 1}`)
	assert.equal(formatListDate(`${year + 1}-05-01`), `1 May ${year + 1}`)
})

test("request date ranges preserve same-day, ongoing, and cross-year values", () => {
	const year = new Date().getFullYear()

	assert.equal(formatListDateRange(`${year}-05-01`, `${year}-05-01`), "1 May")
	assert.equal(formatListDateRange(`${year}-05-01`, `${year}-05-02`), "1 May - 2 May")
	assert.equal(formatListDateRange(`${year}-05-01`, null), "1 May - Ongoing")
	assert.equal(
		formatListDateRange(`${year - 1}-01-01`, `${year}-01-01`),
		`1 Jan ${year - 1} - 1 Jan`
	)
})
