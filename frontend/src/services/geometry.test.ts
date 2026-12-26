import { describe, expect, it } from "vitest";

import { contentBox, toFraction } from "./geometry";

describe("pointer mapping", () => {
  // A 16:9 picture in a square viewer has bars above and below.
  const box = contentBox({ left: 100, top: 50, width: 800, height: 800 }, 1920, 1080);

  it("keeps the aspect ratio and centres the picture", () => {
    expect(box).toEqual({ left: 100, top: 225, width: 800, height: 450 });
  });

  it("maps corners and the centre", () => {
    expect(toFraction(100, 225, box)).toEqual({ x: 0, y: 0 });
    expect(toFraction(500, 450, box)).toEqual({ x: 0.5, y: 0.5 });
    expect(toFraction(900, 675, box)).toEqual({ x: 1, y: 1 });
  });

  it("ignores the bars, except while dragging", () => {
    expect(toFraction(500, 60, box)).toBeNull();
    expect(toFraction(5000, 60, box, true)).toEqual({ x: 1, y: 0 });
  });
});
