/** The New Year look: 1 December to 6 January (Twelfth Night), then it goes by itself. */
export function isHoliday(now: Date = new Date()): boolean {
  return now.getMonth() === 11 || (now.getMonth() === 0 && now.getDate() <= 6);
}

/** The greeting under the lights: days left to the New Year, then the year itself. */
export function greeting(now: Date = new Date()): string {
  const year = now.getFullYear();
  if (now.getMonth() === 0) return `Happy ${year}`;
  const days = Math.round(
    (new Date(year + 1, 0, 1).getTime() - new Date(year, now.getMonth(), now.getDate()).getTime()) / 86_400_000,
  );
  return days === 1 ? `Happy holidays. ${year + 1} starts tonight` : `Happy holidays. ${days} days to ${year + 1}`;
}

/** New Year's Day has fireworks. */
export function isNewYearsDay(now: Date = new Date()): boolean {
  return now.getMonth() === 0 && now.getDate() === 1;
}
