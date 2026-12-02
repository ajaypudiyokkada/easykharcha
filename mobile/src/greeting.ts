/** Which greeting fits the hour in the business's own time zone (never the device's or browser's
 * clock): morning 5:00-11:59, afternoon 12:00-16:59, evening 17:00-20:59, otherwise just "Hello".
 * The hour comes from Intl with the time zone, never from adding hours by hand. */
export type GreetingPeriod = 'morning' | 'afternoon' | 'evening' | 'hello';

export function hourIn(timeZone: string, at: Date = new Date()): number {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone,
    hour: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(at);
  const hour = Number(parts.find((part) => part.type === 'hour')?.value ?? '0');
  return hour === 24 ? 0 : hour;
}

export function greetingPeriod(timeZone: string, at: Date = new Date()): GreetingPeriod {
  const hour = hourIn(timeZone, at);
  if (hour >= 5 && hour < 12) return 'morning';
  if (hour >= 12 && hour < 17) return 'afternoon';
  if (hour >= 17 && hour < 21) return 'evening';
  return 'hello';
}
