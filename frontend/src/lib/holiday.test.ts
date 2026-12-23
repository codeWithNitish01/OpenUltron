import { describe, expect, it } from 'vitest';
import { greeting, isHoliday, isNewYearsDay } from './holiday';

describe('isHoliday', () => {
  it.each([
    [new Date(2026, 10, 30), false],
    [new Date(2026, 11, 1), true],
    [new Date(2026, 11, 26), true],
    [new Date(2027, 0, 6, 23, 59), true],
    [new Date(2027, 0, 7), false],
  ])('%s: %s', (day, on) => {
    expect(isHoliday(day)).toBe(on);
  });
});

describe('greeting', () => {
  it('counts down, then names the year', () => {
    expect(greeting(new Date(2026, 11, 23, 21))).toBe('Happy holidays. 9 days to 2027');
    expect(greeting(new Date(2026, 11, 31, 23, 59))).toBe('Happy holidays. 2027 starts tonight');
    expect(greeting(new Date(2027, 0, 3))).toBe('Happy 2027');
  });

  it('keeps fireworks for New Year’s Day', () => {
    expect(isNewYearsDay(new Date(2027, 0, 1))).toBe(true);
    expect(isNewYearsDay(new Date(2027, 0, 2))).toBe(false);
  });
});
