import type { RefObject } from "react";

import { EASE, MEDIA, ScrollSmoother, ScrollTrigger, SplitText, gsap, useGSAP } from "./motion";
import { PILE, SORTED } from "./storyPile";

// GSAP's side of the home page (motion.ts says who does what). Built inside gsap.matchMedia, so:
// - with reduced motion nothing is created at all, and the page's CSS (its final, readable state) shows as is;
// - when the media changes (a resize past 900 px, the system setting) everything is reverted and rebuilt;
// - on unmount useGSAP reverts every tween, ScrollTrigger, split and the smoother.

type Conditions = { motion: boolean; wide: boolean; mouse: boolean };

export function useHomeChoreography(root: RefObject<HTMLElement | null>) {
  useGSAP(
    () => {
      const mm = gsap.matchMedia(root.current ?? undefined);
      mm.add(MEDIA, (context) => {
        const { motion, wide, mouse } = context.conditions as Conditions;
        if (!motion || !root.current) return;

        // Smooth scroll on desktop with a mouse only: touch screens keep their native, already smooth scrolling.
        const content = root.current.firstElementChild as HTMLElement | null;
        const smoother =
          wide && mouse && content
            ? ScrollSmoother.create({ wrapper: root.current, content, smooth: 1.1, effects: false })
            : null;

        heroEntrance();
        heroDepth();
        const unstage = story(root.current, wide);
        sectionReveals();
        finale();

        // Split text and pin positions depend on the fonts: measure again once they are in.
        void document.fonts?.ready.then(() => ScrollTrigger.refresh());

        return () => {
          unstage();
          smoother?.kill();
        };
      });
      return () => mm.revert();
    },
    { scope: root },
  );
}

/** The one orchestrated entrance: the headline is typed up from behind its words, then the product tilts into place. */
function heroEntrance() {
  const title = SplitText.create(".hero h1", { type: "words,chars", mask: "words" });
  gsap
    .timeline({ defaults: { ease: EASE.arrive } })
    .from(".hero-grid", { opacity: 0, scale: 1.12, duration: 1.8 }, 0)
    .from(".hero-glow", { opacity: 0, yPercent: 30, duration: 2 }, 0.2)
    .from(title.chars, { yPercent: 118, duration: 1.15, stagger: 0.018 }, 0.1)
    .from(".hero .lead", { y: 20, opacity: 0, duration: 1 }, 0.55)
    .from(".hero .cta", { y: 20, opacity: 0, duration: 1 }, 0.68)
    .from(
      ".stage",
      {
        yPercent: 22,
        rotateX: 28,
        scale: 0.9,
        opacity: 0,
        transformPerspective: 1800,
        transformOrigin: "50% 0%",
        duration: 1.7,
      },
      0.75,
    );
}

/** Layers moving at different speeds as the hero scrolls away: grid slowest, copy faster, the stage flattens. */
function heroDepth() {
  gsap
    .timeline({ scrollTrigger: { trigger: ".hero", start: "top top", end: "bottom top", scrub: true } })
    .to(".hero-grid", { yPercent: 30, ease: "none" }, 0)
    .to(".hero-glow", { yPercent: 45, scale: 1.2, ease: "none" }, 0)
    .to(".hero-copy", { yPercent: -35, opacity: 0, ease: "none" }, 0);
  // The stage starts leaning back like a screen on a desk and straightens up as it reaches the middle.
  gsap.fromTo(
    ".stage-wrap",
    { rotateX: 7, scale: 0.97, transformPerspective: 2000, transformOrigin: "50% 100%" },
    {
      rotateX: 0,
      scale: 1,
      ease: "none",
      scrollTrigger: { trigger: ".stage-wrap", start: "top 85%", end: "center 55%", scrub: true },
    },
  );
}

/**
 * The signature moment. The story is pinned: on the left the five sentences replace each other, on the right the
 * inbox fills with orders (PDF, spreadsheet, "same as last time"), one is retyped line by line, OrderDesk sorts and
 * reads them, they become drafts waiting for approval, and the reply goes out. Scrubbed: the scroll is the playhead.
 * Returns a function that puts the section back in its static layout.
 */
function story(root: HTMLElement, wide: boolean): () => void {
  const section = root.querySelector<HTMLElement>(".story");
  if (!section) return () => undefined;
  section.classList.add("is-staged"); // the pinned layout (styles.css); without it the sentences are a plain list

  const chapters = gsap.utils.toArray<HTMLElement>(".chapter", section);
  const claims = chapters.map((chapter) =>
    SplitText.create(chapter.querySelector(".claim"), { type: "words", mask: "words" }),
  );
  const rests = chapters.map((chapter) => chapter.querySelector(".rest"));
  const ticks = gsap.utils.toArray<HTMLElement>(".story-ticks i", section);
  const cards = gsap.utils.toArray<HTMLElement>(".pile-card", section);
  const focus = cards[cards.length - 1]; // the email being retyped by hand
  const typing = focus ? gsap.utils.toArray<HTMLElement>(".bar i", focus) : [];
  const tags = gsap.utils.toArray<HTMLElement>(".pile-card .tag", section);
  const spread = wide ? 1 : 0.62; // a narrower desk on a phone

  gsap.set(chapters.slice(1), { autoAlpha: 0 });
  gsap.set(cards, { autoAlpha: 0 });

  const tl = gsap.timeline({
    defaults: { ease: "none" },
    scrollTrigger: {
      trigger: section,
      start: "top top",
      end: () => `+=${window.innerHeight * (wide ? 5 : 4.2)}`,
      pin: true,
      pinSpacing: true, // .home is a flex column, where ScrollTrigger leaves it off by default
      scrub: 0.7,
      anticipatePin: 1,
      invalidateOnRefresh: true,
    },
  });

  ticks.forEach((tick, index) => tl.fromTo(tick, { scaleX: 0 }, { scaleX: 1, duration: 1 }, index));

  // Sentence i hands over to sentence i + 1 near the end of its stretch of scroll.
  for (let i = 0; i < chapters.length - 1; i += 1) {
    const at = i + 0.82;
    tl.to(claims[i]!.words, { yPercent: -112, duration: 0.22, stagger: 0.012, ease: EASE.leave }, at)
      .to(rests[i] ?? [], { autoAlpha: 0, y: -18, duration: 0.18, ease: EASE.leave }, at)
      .set(chapters[i]!, { autoAlpha: 0 }, at + 0.26)
      .set(chapters[i + 1]!, { autoAlpha: 1 }, at + 0.24)
      .from(claims[i + 1]!.words, { yPercent: 112, duration: 0.3, stagger: 0.014, ease: EASE.arrive }, at + 0.24)
      .from(rests[i + 1] ?? [], { autoAlpha: 0, y: 18, duration: 0.26, ease: EASE.arrive }, at + 0.34);
  }

  // 0. The inbox fills: each email drops onto the pile and lands at its own angle.
  cards.forEach((card, index) => {
    const pose = PILE[index]!;
    tl.fromTo(
      card,
      { autoAlpha: 0, x: pose.x * spread + 160, y: -320, rotation: pose.r * 3, scale: 1.08 },
      { autoAlpha: 1, x: pose.x * spread, y: pose.y * spread, rotation: pose.r, scale: 1, duration: 0.3, ease: EASE.land },
      0.05 + index * 0.11,
    );
  });

  // 1. Retyped by hand: one email is lifted, the others dim, its lines are copied one by one.
  if (focus) {
    tl.to(cards.slice(0, -1), { autoAlpha: 0.45, duration: 0.2 }, 1.05)
      .to(focus, { y: -40 * spread, rotation: 0, scale: 1.12, duration: 0.25, ease: EASE.move }, 1.05)
      .fromTo(typing, { scaleX: 0 }, { scaleX: 1, duration: 0.16, stagger: 0.14 }, 1.25);
  }

  // 2. OrderDesk reads: the pile is sorted into one neat column, and each email is marked as read.
  cards.forEach((card, index) => {
    const pose = SORTED[index]!;
    tl.to(
      card,
      { autoAlpha: 1, x: 0, y: pose.y * spread, rotation: 0, scale: 1, duration: 0.35, ease: EASE.move },
      2.0 + index * 0.04,
    );
  });
  tl.fromTo(tags, { scale: 0, autoAlpha: 0 }, { scale: 1, autoAlpha: 1, duration: 0.12, stagger: 0.06, ease: EASE.land }, 2.4);

  // 3. The team keeps the last word: the emails become a stack of drafts behind one quotation waiting for approval.
  // The drafts peek out above the quotation, the newest nearest (the quotation's top edge is set in styles.css).
  const behind = wide ? -126 : -104;
  cards.forEach((card, index) => {
    const depth = cards.length - 1 - index; // 0 for the last email, the nearest draft
    tl.to(
      card,
      { y: behind - depth * 9, scale: 0.9 - depth * 0.035, autoAlpha: 1 - depth * 0.13, duration: 0.3, ease: EASE.move },
      3.0,
    );
  });
  tl.to(tags, { autoAlpha: 0, duration: 0.1 }, 3.0);
  tl.fromTo(
    ".pile-quote",
    { autoAlpha: 0, y: 80, rotateX: -35, transformPerspective: 1200 },
    { autoAlpha: 1, y: 0, rotateX: 0, duration: 0.35, ease: EASE.arrive },
    3.12,
  )
    .fromTo(".pile-quote .pile-stamp.wait", { autoAlpha: 0, scale: 1.6, rotation: -14 }, { autoAlpha: 1, scale: 1, rotation: -4, duration: 0.14, ease: EASE.land }, 3.4)
    .to(".pile-quote .pile-stamp.wait", { autoAlpha: 0, duration: 0.06 }, 3.7)
    .fromTo(".pile-quote .pile-stamp.ok", { autoAlpha: 0, scale: 1.6, rotation: 10 }, { autoAlpha: 1, scale: 1, rotation: 3, duration: 0.14, ease: EASE.land }, 3.7);

  // 4. Ready: the draft is in the ERP, and the reply slides out to the client.
  tl.fromTo(".pile-quote .pile-saved", { autoAlpha: 0, y: 8 }, { autoAlpha: 1, y: 0, duration: 0.15 }, 4.25)
    .fromTo(
      ".pile-reply",
      { autoAlpha: 0, x: 0, y: 30, rotation: 0 },
      { autoAlpha: 1, x: 120 * spread, y: 92 * spread, rotation: 4, duration: 0.4, ease: EASE.arrive },
      4.3,
    )
    .to({}, { duration: 0.4 }); // hold the last picture before the pin lets go

  return () => section.classList.remove("is-staged");
}

/** Headings typed up word by word, and their paragraphs following, the first time they come into view. */
function sectionReveals() {
  gsap.utils.toArray<HTMLElement>(".split-reveal").forEach((heading) => {
    const split = SplitText.create(heading, { type: "words", mask: "words" });
    gsap.from(split.words, {
      yPercent: 112,
      duration: 1,
      stagger: 0.05,
      ease: EASE.arrive,
      scrollTrigger: { trigger: heading, start: "top 86%", once: true },
    });
  });
  gsap.utils.toArray<HTMLElement>(".fade-reveal").forEach((element) => {
    gsap.from(element, {
      y: 24,
      opacity: 0,
      duration: 1,
      ease: EASE.arrive,
      scrollTrigger: { trigger: element, start: "top 88%", once: true },
    });
  });
  // The route panel tilts up from the desk as it scrolls in, like the hero's stage.
  gsap.fromTo(
    ".route-panel",
    { y: 110, rotateX: 16, scale: 0.93, transformPerspective: 2000, transformOrigin: "50% 0%" },
    {
      y: 0,
      rotateX: 0,
      scale: 1,
      ease: "none",
      scrollTrigger: { trigger: ".route-panel", start: "top bottom", end: "top 30%", scrub: true },
    },
  );
}

/** The closing card opens up to its full width as it arrives, its dot grid drifting slower than the page. */
function finale() {
  gsap.fromTo(
    ".finale",
    { clipPath: "inset(7% 9% round 56px)" },
    {
      clipPath: "inset(0% 0% round 28px)",
      ease: "none",
      scrollTrigger: { trigger: ".finale", start: "top bottom", end: "top 35%", scrub: true },
    },
  );
  gsap.fromTo(
    ".finale-grid",
    { yPercent: -12 },
    { yPercent: 12, ease: "none", scrollTrigger: { trigger: ".finale", start: "top bottom", end: "bottom top", scrub: true } },
  );
}
