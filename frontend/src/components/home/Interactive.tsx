import { motion, useMotionTemplate, useMotionValue, useReducedMotion, useSpring, useTransform } from "motion/react";
import type { HTMLMotionProps } from "motion/react";
import type { PointerEvent, ReactNode } from "react";

import { SOFT_SPRING, SPRING } from "./motion";

// Motion's side of the home page: what the visitor touches. GSAP never animates these elements (motion.ts).

/** A pull toward the pointer, a few pixels at most (mouse only, never with reduced motion). */
function useMagnet(strength: number) {
  const reduce = useReducedMotion();
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const springX = useSpring(x, SPRING);
  const springY = useSpring(y, SPRING);
  return {
    style: { x: springX, y: springY },
    onPointerMove(event: PointerEvent<HTMLElement>) {
      if (reduce || event.pointerType !== "mouse") return;
      const box = event.currentTarget.getBoundingClientRect();
      x.set((event.clientX - (box.left + box.width / 2)) * strength);
      y.set((event.clientY - (box.top + box.height / 2)) * strength);
    },
    onPointerLeave() {
      x.set(0);
      y.set(0);
    },
  };
}

type ButtonProps = Omit<HTMLMotionProps<"button">, "children"> & { children: ReactNode };

/** The home page's call-to-action button: drawn toward the pointer, pressed in on a click. */
export function HomeButton({ children, disabled, className, ...rest }: ButtonProps) {
  const magnet = useMagnet(0.12);
  return (
    <motion.button
      {...rest}
      className={className}
      disabled={disabled}
      style={magnet.style}
      onPointerMove={magnet.onPointerMove}
      onPointerLeave={magnet.onPointerLeave}
      whileHover={disabled ? undefined : { scale: 1.03 }}
      whileTap={disabled ? undefined : { scale: 0.96 }}
      transition={SPRING}
    >
      {children}
    </motion.button>
  );
}

type LinkProps = Omit<HTMLMotionProps<"a">, "children"> & { children: ReactNode };

export function HomeLink({ children, className, ...rest }: LinkProps) {
  const magnet = useMagnet(0.12);
  return (
    <motion.a
      {...rest}
      className={className}
      style={magnet.style}
      onPointerMove={magnet.onPointerMove}
      onPointerLeave={magnet.onPointerLeave}
      whileHover={{ scale: 1.03 }}
      whileTap={{ scale: 0.96 }}
      transition={SPRING}
    >
      {children}
    </motion.a>
  );
}

const TILT_DEGREES = 7;

/**
 * A card that lands in place when it scrolls into view, then leans toward the pointer with a soft light on its surface.
 * Two layers, so the entrance and the tilt never fight over the same transform.
 */
export function TiltCard({ index, children, className }: { index: number; children: ReactNode; className?: string }) {
  const reduce = useReducedMotion();
  const px = useMotionValue(0.5); // the pointer on the card, 0..1
  const py = useMotionValue(0.5);
  const rotateY = useSpring(useTransform(px, [0, 1], [-TILT_DEGREES, TILT_DEGREES]), SOFT_SPRING);
  const rotateX = useSpring(useTransform(py, [0, 1], [TILT_DEGREES, -TILT_DEGREES]), SOFT_SPRING);
  const lightX = useTransform(px, (v) => `${v * 100}%`);
  const lightY = useTransform(py, (v) => `${v * 100}%`);
  const light = useMotionTemplate`radial-gradient(420px circle at ${lightX} ${lightY}, var(--card-light), transparent 60%)`;

  function move(event: PointerEvent<HTMLElement>) {
    if (reduce || event.pointerType !== "mouse") return;
    const box = event.currentTarget.getBoundingClientRect();
    px.set((event.clientX - box.left) / box.width);
    py.set((event.clientY - box.top) / box.height);
  }
  function leave() {
    px.set(0.5);
    py.set(0.5);
  }

  return (
    <motion.div
      className="tilt-shell"
      initial={{ opacity: 0, y: 48, rotateX: 14 }}
      whileInView={{ opacity: 1, y: 0, rotateX: 0 }}
      viewport={{ once: true, amount: 0.35 }}
      transition={{ ...SOFT_SPRING, delay: index * 0.12 }}
      style={{ transformPerspective: 1000 }}
    >
      <motion.article
        className={className}
        onPointerMove={move}
        onPointerLeave={leave}
        style={{ rotateX, rotateY, transformPerspective: 900 }}
        whileHover={reduce ? undefined : { y: -6 }}
        transition={SOFT_SPRING}
      >
        <motion.span className="tilt-light" style={{ backgroundImage: light }} aria-hidden="true" />
        {children}
      </motion.article>
    </motion.div>
  );
}
