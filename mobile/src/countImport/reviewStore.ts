/** The owner's review choices for one stock-count import, kept on the device (web `localStorage`,
 * native `SecureStore`) so a reload resumes, and handed to the next step (SC-8). Any storage failure
 * just means "nothing saved". */

import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

import type { ReviewState } from '../api/countReview';
import { emptyState } from './review';

const key = (importId: number) => `easykharcha.count_review.${importId}`;

export const reviewStorage = {
  async load(importId: number): Promise<ReviewState> {
    try {
      const raw =
        Platform.OS === 'web'
          ? typeof localStorage === 'undefined'
            ? null
            : localStorage.getItem(key(importId))
          : await SecureStore.getItemAsync(key(importId));
      if (!raw) return emptyState();
      const parsed = JSON.parse(raw) as ReviewState;
      return {
        choices: parsed.choices && typeof parsed.choices === 'object' ? parsed.choices : {},
        listedTwice:
          parsed.listedTwice && typeof parsed.listedTwice === 'object' ? parsed.listedTwice : {},
        unitWords: parsed.unitWords && typeof parsed.unitWords === 'object' ? parsed.unitWords : {},
      };
    } catch {
      return emptyState();
    }
  },
  async save(importId: number, state: ReviewState): Promise<void> {
    try {
      const value = JSON.stringify(state);
      if (Platform.OS === 'web') {
        if (typeof localStorage !== 'undefined') localStorage.setItem(key(importId), value);
      } else {
        await SecureStore.setItemAsync(key(importId), value);
      }
    } catch {
      // Best effort only.
    }
  },
  async clear(importId: number): Promise<void> {
    try {
      if (Platform.OS === 'web') {
        if (typeof localStorage !== 'undefined') localStorage.removeItem(key(importId));
      } else {
        await SecureStore.deleteItemAsync(key(importId));
      }
    } catch {
      // Best effort only.
    }
  },
};
