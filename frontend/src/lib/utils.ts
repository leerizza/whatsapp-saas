import { clsx, type ClassValue } from 'clsx';
import { extendTailwindMerge } from 'tailwind-merge';

/** tailwind-merge must know the D24 scale, or it reads `text-caption` as a colour. */
const twMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      'font-size': [{ text: ['caption', 'body', 'heading', 'title', 'display'] }],
      shadow: [{ shadow: ['overlay'] }],
    },
  },
});

/** Merges Tailwind classes so a caller's class wins over a component's default. */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
