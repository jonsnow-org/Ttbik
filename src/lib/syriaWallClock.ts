/**
 * The medical bot keeps appointment times as the clock on the clinic's wall (a doctor's «09:00» is stored as 09:00 in the
 * server's UTC fields). So «now» has to be read off the same wall: Syria is UTC+3 all year.
 */
export const syriaWallNow = (at: number = Date.now()): Date => new Date(at + 3 * 3600_000);
