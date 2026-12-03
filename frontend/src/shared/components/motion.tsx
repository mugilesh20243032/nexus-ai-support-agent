import { motion, type HTMLMotionProps } from "framer-motion";
import type { ReactNode } from "react";
import { useMotionSafe } from "../hooks";
import { cx } from "../cx";

/** Route transition: fade + 8px rise, 200ms. Reduced motion -> opacity only. */
export function PageTransition({ children, className }: { children: ReactNode; className?: string }) {
  const move = useMotionSafe();
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y: move ? 8 : 0 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: move ? -4 : 0 }}
      transition={{ duration: 0.2, ease: [0.2, 0, 0, 1] }}
    >
      {children}
    </motion.div>
  );
}

const listVariants = { hidden: {}, show: { transition: { staggerChildren: 0.04 } } };

/** Parent for staggered entrances. Children should be <StaggerItem> or <AnimatedCard>. */
export function StaggeredList({ children, className, as = "div" }: { children: ReactNode; className?: string; as?: "div" | "ul" | "ol" }) {
  const C = as === "ul" ? motion.ul : as === "ol" ? motion.ol : motion.div;
  return <C className={className} variants={listVariants} initial="hidden" animate="show">{children}</C>;
}

export function StaggerItem({ children, className, as = "div" }: { children: ReactNode; className?: string; as?: "div" | "li" }) {
  const move = useMotionSafe();
  const C = as === "li" ? motion.li : motion.div;
  return (
    <C className={className}
      variants={{ hidden: { opacity: 0, y: move ? 6 : 0 }, show: { opacity: 1, y: 0, transition: { duration: 0.22 } } }}>
      {children}
    </C>
  );
}

/** Card with staggered entrance (when inside StaggeredList) and a subtle hover lift. */
export function AnimatedCard({ children, className, interactive = false, ...rest }:
  { children: ReactNode; className?: string; interactive?: boolean } & HTMLMotionProps<"div">) {
  const move = useMotionSafe();
  return (
    <motion.div
      {...rest}
      variants={{ hidden: { opacity: 0, y: move ? 8 : 0 }, show: { opacity: 1, y: 0, transition: { duration: 0.25 } } }}
      whileHover={interactive && move ? { y: -2, boxShadow: "var(--shadow-md)" } : undefined}
      transition={{ type: "spring", stiffness: 400, damping: 30 }}
      className={cx("rounded-lg border border-line bg-surface shadow-sm", className)}
    >
      {children}
    </motion.div>
  );
}
