import { Platform } from 'react-native';

/** After a failed Save: scrolls the first field marked invalid into view (web; the app is web
 * first). Waits a tick so the error messages have rendered. */
export function scrollToFirstError(): void {
  if (Platform.OS !== 'web' || typeof document === 'undefined') return;
  setTimeout(() => {
    const first = document.querySelector('[aria-invalid="true"]');
    if (first && 'scrollIntoView' in first) {
      (first as HTMLElement).scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, 50);
}
