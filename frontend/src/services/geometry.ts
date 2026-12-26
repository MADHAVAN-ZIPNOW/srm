/** Where the picture really is inside the video element (object-fit: contain adds bars),
 *  and a pointer position as fractions of the remote monitor. */

export interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

export function contentBox(element: Box, videoWidth: number, videoHeight: number): Box {
  const scale = Math.min(element.width / videoWidth, element.height / videoHeight);
  const width = videoWidth * scale;
  const height = videoHeight * scale;
  return {
    left: element.left + (element.width - width) / 2,
    top: element.top + (element.height - height) / 2,
    width,
    height,
  };
}

/** null when the pointer is on the bars, unless clamp is set (while dragging). */
export function toFraction(clientX: number, clientY: number, box: Box, clamp = false) {
  if (!box.width || !box.height) return null;
  let x = (clientX - box.left) / box.width;
  let y = (clientY - box.top) / box.height;
  if (!clamp && (x < 0 || x > 1 || y < 0 || y > 1)) return null;
  x = Math.min(1, Math.max(0, x));
  y = Math.min(1, Math.max(0, y));
  return { x: Number(x.toFixed(5)), y: Number(y.toFixed(5)) };
}
