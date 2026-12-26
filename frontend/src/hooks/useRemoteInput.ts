/** Captures mouse and keyboard over the video and forwards them while control is on. */

import { useEffect, type RefObject } from "react";

import { contentBox, toFraction } from "../services/geometry";

const BUTTONS = ["left", "middle", "right"];

export function useRemoteInput(
  surface: RefObject<HTMLDivElement | null>,
  video: RefObject<HTMLVideoElement | null>,
  enabled: boolean,
  send: (message: object) => void,
) {
  useEffect(() => {
    const element = surface.current;
    if (!element || !enabled) return;
    let pending: PointerEvent | null = null;
    let frame = 0;
    const held = new Set<string>();

    const position = (event: MouseEvent, clamp: boolean) => {
      const picture = video.current;
      if (!picture?.videoWidth) return null;
      const box = contentBox(picture.getBoundingClientRect(), picture.videoWidth, picture.videoHeight);
      return toFraction(event.clientX, event.clientY, box, clamp);
    };

    const flush = () => {
      cancelAnimationFrame(frame);
      frame = 0;
      const event = pending;
      pending = null;
      const point = event && position(event, held.size > 0);
      if (point) send({ t: "move", ...point });
    };

    const move = (event: PointerEvent) => {
      pending = event;
      frame ||= requestAnimationFrame(flush); // at most one move per screen refresh
    };

    const down = (event: PointerEvent) => {
      const button = BUTTONS[event.button];
      const point = position(event, false);
      if (!button || !point) return;
      event.preventDefault();
      element.focus();
      element.setPointerCapture(event.pointerId);
      flush();
      held.add(button);
      send({ t: "down", b: button, ...point });
    };

    const up = (event: PointerEvent) => {
      const button = BUTTONS[event.button];
      if (!button || !held.delete(button)) return;
      event.preventDefault();
      pending = null;
      send({ t: "up", b: button, ...position(event, true) });
    };

    const wheel = (event: WheelEvent) => {
      const point = position(event, false);
      if (!point) return;
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 40 : event.deltaMode === 2 ? 400 : 1;
      send({ t: "wheel", ...point, dx: event.deltaX * unit, dy: event.deltaY * unit });
    };

    const key = (event: KeyboardEvent) => {
      event.preventDefault();
      event.stopPropagation();
      send({ t: "key", a: event.type === "keydown" ? "down" : "up", code: event.code, key: event.key });
    };

    const release = () => {
      held.clear();
      send({ t: "release" });
    };
    const noMenu = (event: Event) => event.preventDefault();

    element.addEventListener("pointermove", move);
    element.addEventListener("pointerdown", down);
    element.addEventListener("pointerup", up);
    element.addEventListener("pointercancel", release);
    element.addEventListener("wheel", wheel, { passive: false });
    element.addEventListener("keydown", key);
    element.addEventListener("keyup", key);
    element.addEventListener("blur", release);
    element.addEventListener("contextmenu", noMenu);
    window.addEventListener("blur", release);
    element.focus();

    return () => {
      cancelAnimationFrame(frame);
      release();
      element.removeEventListener("pointermove", move);
      element.removeEventListener("pointerdown", down);
      element.removeEventListener("pointerup", up);
      element.removeEventListener("pointercancel", release);
      element.removeEventListener("wheel", wheel);
      element.removeEventListener("keydown", key);
      element.removeEventListener("keyup", key);
      element.removeEventListener("blur", release);
      element.removeEventListener("contextmenu", noMenu);
      window.removeEventListener("blur", release);
    };
  }, [surface, video, enabled, send]);
}
