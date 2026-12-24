// pace.js - how fine a picture the phone can keep up with while the 3D sea floor moves (index.html). At rest every dot
// of the screen is drawn; on the move, as many as come out at the speed the screen can show them. What a phone managed
// is remembered (app.js), so it starts right the next time.
"use strict";
class Pace {
  constructor(kept = 0) {
    this.steps = [1, 0.84, 0.7, 0.58, 0.48]; // of the dots each way
    this.i = Math.max(0, Math.min(this.steps.length - 1, kept | 0));
    this.wait = 6000; // how long it must have been smooth before finer is tried again
    this.fell = this.rose = this.off = -1e9; // when it last went coarser, and finer, and was let be
    this.from = null; // where it was when it began to go coarser: {i, mean}
    this.start();
  }
  get scale() { return this.steps[this.i]; }
  // On the move from here
  start() {
    this.last = this.n = this.sum = this.slow = this.good = 0;
  }
  // One more picture of a moving map, at a time in ms. -> true when the number of dots should change
  tick(t) {
    const gap = this.last ? t - this.last : 0;
    this.last = t;
    if (!gap || gap > 260) return false; // the first one, or the page was away
    this.n++;
    this.sum += gap;
    if (gap > 26) this.slow++;
    if (this.n < 14) return false;
    const mean = this.sum / this.n, slow = mean > 21.5 || this.slow > 4; // under about 47 pictures a second
    this.n = this.sum = this.slow = 0;
    const last = this.steps.length - 1, to = i => {
      this.i = i;
      this.last = this.good = 0; // (the change itself holds a picture up: not counted)
      return true;
    };
    if (slow) {
      this.good = 0;
      if (t - this.off < 60000) return false;
      if (!this.from) this.from = { i: this.i, mean };
      if (this.i === last) {
        // As coarse as it goes, and no quicker for it: it isn't the dots that take the time, so back to a fine picture
        if (this.from.i === last || mean < this.from.mean * 0.88) return false;
        const i = this.from.i;
        this.from = null;
        this.off = t;
        return to(i);
      }
      if (t - this.rose < 3000) this.wait = Math.min(48000, this.wait * 2); // the finer one tried was too much
      this.fell = t;
      return to(Math.min(last, this.i + (mean > 40 ? 2 : 1)));
    }
    this.from = null;
    this.good++;
    if (this.i && this.good >= 5 && t - this.fell > this.wait) {
      this.rose = t;
      return to(this.i - 1);
    }
    return false;
  }
}
if (typeof module !== "undefined") module.exports = Pace; // the tests
