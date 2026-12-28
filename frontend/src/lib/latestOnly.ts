// A screen that loads one patient, then another, must not let the first reply land on the second. Call begin() when a load starts; the
// function it returns is true only while no newer load has begun.
export function latestOnly() {
  let newest = 0
  return function begin(): () => boolean {
    const mine = ++newest
    return () => mine === newest
  }
}
