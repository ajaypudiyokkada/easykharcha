import { Redirect } from 'expo-router';
import React from 'react';

/** The old Buy screen: Purchases now live under Stock (Step UX-1), so the old route still works and
 * lands on the Stock tab's Purchases chip. */
export default function Buy() {
  return <Redirect href="/stock?filter=purchases" />;
}
