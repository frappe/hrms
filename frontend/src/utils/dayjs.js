import dayjs from "dayjs"
import updateLocale from "dayjs/plugin/updateLocale"
import localizedFormat from "dayjs/plugin/localizedFormat"
import relativeTime from "dayjs/plugin/relativeTime"
import isToday from "dayjs/plugin/isToday"
import isYesterday from "dayjs/plugin/isYesterday"
import isBetween from "dayjs/plugin/isBetween"

dayjs.extend(updateLocale)
dayjs.extend(localizedFormat)
dayjs.extend(relativeTime)
dayjs.extend(isToday)
dayjs.extend(isYesterday)
dayjs.extend(isBetween)

export const formatListDate = (value) => {
	const date = dayjs(value)
	return date.format(date.isSame(dayjs(), "year") ? "D MMM" : "D MMM YYYY")
}

export const formatListDateRange = (from, to) => {
	const start = formatListDate(from)
	if (!to) return `${start} - Ongoing`
	if (dayjs(from).isSame(dayjs(to), "day")) return start
	return `${start} - ${formatListDate(to)}`
}

export default dayjs
