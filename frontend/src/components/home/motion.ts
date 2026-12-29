// The home page's animation language, shared by both libraries so they feel like one system.
//
// Who does what (never both on the same element):
// - GSAP + ScrollTrigger: the page's choreography. The hero entrance, everything tied to the scroll position (the
//   pinned story, the hero's depth, section transitions), split text, and the smooth scroll on desktop.
// - Motion: what a visitor touches. Buttons, the route tabs, the trust cards, and small swaps inside a component.
// - CSS: the hero stage's own state machine (data-phase) and the route graph's colours; the graph's envelope keeps its
//   own frame loop, because it follows the real edge paths.
//
// The idea behind every movement: mail being handled. Pieces arrive and settle like paper dropped on a desk, text is
// typed in from behind a mask, and what a visitor touches answers with a spring.

import { useGSAP } from "@gsap/react";
import gsap from "gsap";
import { ScrollSmoother } from "gsap/ScrollSmoother";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { SplitText } from "gsap/SplitText";

gsap.registerPlugin(useGSAP, ScrollTrigger, ScrollSmoother, SplitText);

export { gsap, ScrollSmoother, ScrollTrigger, SplitText, useGSAP };

/** GSAP eases: things arrive fast and settle slowly (paper landing), and move between places evenly. */
export const EASE = {
  arrive: "expo.out",
  move: "power3.inOut",
  leave: "power2.in",
  land: "back.out(1.5)",
} as const;

/** Motion springs: firm for small controls, soft for cards. */
export const SPRING = { type: "spring", stiffness: 420, damping: 32, mass: 0.6 } as const;
export const SOFT_SPRING = { type: "spring", stiffness: 170, damping: 22, mass: 0.9 } as const;

/** The media conditions every scroll animation is built under (gsap.matchMedia). */
export const MEDIA = {
  motion: "(prefers-reduced-motion: no-preference)",
  wide: "(min-width: 901px)",
  mouse: "(hover: hover) and (pointer: fine)",
} as const;
