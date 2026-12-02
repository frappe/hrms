export function isFinished(item) {
	return Boolean(item.done || item.skipped);
}
