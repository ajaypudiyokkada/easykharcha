import { useRouter } from 'expo-router';
import React, { useState } from 'react';
import { Image, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useAuth } from '../auth/AuthContext';
import { can, isLimitedRole } from '../auth/permissions';
import { useMinWidth } from '../hooks/useMinWidth';
import { badgeText, dismissNotice } from '../kitchen/kitchenStore';
import { dismissFloorNotice } from '../kitchen/floorStore';
import { useFloorNav } from '../kitchen/useFloorNav';
import { useKitchenNav } from '../kitchen/useKitchenNav';
import { roleLabel } from '../labels';
import { ProfileSheet } from '../screens/ProfileSheet';
import { strings } from '../strings';
import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { Avatar } from './Avatar';
import { MIN_TOUCH_TARGET, NAV_SIDE_BREAKPOINT, NAV_SIDE_WIDTH } from './constants';
import { Icon, type IconName } from './Icon';
import { Sheet } from './Sheet';
import { Body, Small } from './Text';
import { Wordmark } from './Wordmark';

const BUSINESS_MARK_SIZE = 28;

/** The signed-in business's own logo, or (no logo yet) its first initial in a circle — this app's
 * own brand (the EasyKharcha wordmark) never appears in a business workspace's chrome; this is what
 * takes its place in the phone top bar and, alongside the wordmark, the desktop side menu. */
function BusinessMark({ name, logo }: { name: string; logo: string | null }) {
  if (logo) {
    return (
      <Image source={{ uri: logo }} accessibilityLabel={name} style={styles.businessMarkImage} />
    );
  }
  return (
    <View style={styles.businessMarkInitial}>
      <Small style={styles.businessMarkInitialText}>
        {name.trim().charAt(0).toUpperCase() || '?'}
      </Small>
    </View>
  );
}

export type NavKey =
  | 'home'
  | 'stock'
  | 'buy'
  | 'reports'
  | 'sales'
  | 'wastage'
  | 'alerts'
  | 'team'
  | 'settings'
  | 'kitchen'
  | 'floor'
  | 'newOrder';

type NavItem = {
  key: NavKey;
  label: string;
  icon: IconName;
  href: string;
  /** Undefined means "always shown to anyone who reaches the shell at all" — Home/Reports and the
   * not-yet-built Sales/Wastage/Alerts placeholders don't have a permission to check yet. An array
   * means "any one of these" — Team is visible to both the Owner (team.manage) and the Manager
   * (team.view), who see different things once they're there. */
  permission?: string | string[];
  /** Open-token count shown on the item (Kitchen). */
  badge?: number;
};

function hasNavPermission(permissions: string[], required: string | string[] | undefined): boolean {
  if (!required) return true;
  const list = Array.isArray(required) ? required : [required];
  return list.some((permission) => can(permissions, permission));
}

function navItems(
  s: typeof strings.nav,
  limited: boolean,
): { primary: NavItem[]; more: NavItem[] } {
  if (limited) {
    return {
      primary: [
        { key: 'home', label: s.today, icon: 'home', href: '/home' },
        {
          key: 'wastage',
          label: s.wastage,
          icon: 'wastage',
          href: '/wastage',
          permission: 'wastage.create',
        },
      ],
      more: [],
    };
  }
  // The owner's day, in order: Today, Sales, Stock, Wastage, Reports. Buy lives in Stock; the rest
  // sit under the avatar (phone) or below a divider in the side menu (desktop).
  return {
    primary: [
      { key: 'home', label: s.today, icon: 'home', href: '/home' },
      { key: 'sales', label: s.sales, icon: 'sales', href: '/sales', permission: 'sales.view' },
      { key: 'stock', label: s.stock, icon: 'stock', href: '/stock', permission: 'stock.view' },
      {
        key: 'wastage',
        label: s.wastage,
        icon: 'wastage',
        href: '/wastage',
        permission: 'wastage.view_all',
      },
      {
        key: 'reports',
        label: s.reports,
        icon: 'reports',
        href: '/reports',
        permission: 'reports.view',
      },
    ],
    more: [
      { key: 'alerts', label: s.alerts, icon: 'alert', href: '/alerts', permission: 'alerts.view' },
      {
        key: 'team',
        label: s.team,
        icon: 'team',
        href: '/team',
        permission: ['team.manage', 'team.view'],
      },
      {
        key: 'settings',
        label: s.settings,
        icon: 'settings',
        href: '/settings',
        // Managers with the owner's menu switch on reach the menu and stock settings only.
        permission: ['settings.manage', 'sellitems.manage', 'stockitems.manage'],
      },
    ],
  };
}

type Props = {
  active: NavKey;
  children: React.ReactNode;
};

/**
 * The inner-app chrome: a bottom tab bar on phones, a side menu from `NAV_SIDE_BREAKPOINT` up —
 * matching the approved prototype. Every screen that's part of the signed-in app (Home, Stock, Buy,
 * the "Coming soon" placeholders, ...) wraps its own content in this, the same way every screen
 * already wraps its content in `Screen`. Items only show if the signed-in user's permissions include
 * them — hiding is for neatness only, the server is the real check (see `can()`).
 */
export function AppShell({ active, children }: Props) {
  const router = useRouter();
  const { user, businesses } = useAuth();
  const insets = useSafeAreaInsets();
  const isWide = useMinWidth(NAV_SIDE_BREAKPOINT);
  const [moreOpen, setMoreOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);

  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  const limited = isLimitedRole(permissions);
  const kitchen = useKitchenNav();
  const floor = useFloorNav();
  const isService = business?.role === 'service';
  const { primary: navPrimary, more: baseMore } = navItems(strings.nav, limited);
  // Service staff have no Today: Floor (and Kitchen only with kitchen.use) is their whole menu.
  const basePrimary = isService ? [] : navPrimary;
  // Kitchen (only with kitchen.use and the add-on on). The two-item bar of a Head chef or Helper has
  // room, so it goes there; the full bar already has four tabs plus More, so it goes first in More
  // (the More tab carries the badge) and, on a wide screen, simply in the side menu.
  const kitchenItem: NavItem = {
    key: 'kitchen',
    label: strings.nav.kitchen,
    icon: 'kitchen',
    href: '/kitchen',
    badge: kitchen.count,
  };
  // Floor (floor.view and the add-on on): same placement rule, after Kitchen, and the badge is the
  // number of running orders (what the Floor screen lists), hidden at 0.
  const floorItem: NavItem = {
    key: 'floor',
    label: strings.nav.floor,
    icon: 'floor',
    href: '/floor',
    badge: floor.running,
  };
  const extras = isService
    ? [...(floor.show ? [floorItem] : []), ...(kitchen.show ? [kitchenItem] : [])]
    : [...(kitchen.show ? [kitchenItem] : []), ...(floor.show ? [floorItem] : [])];
  // "Buy history" opens the Purchases chip of Stock; only the phone's More sheet lists it, since the
  // desktop Stock screen already has the chip.
  const buyHistory: NavItem = {
    key: 'buy',
    label: strings.nav.buyHistory,
    icon: 'buy',
    href: '/stock?filter=purchases',
    permission: 'purchases.view',
  };
  const primary = limited ? [...basePrimary, ...extras] : basePrimary;
  const more = limited ? baseMore : [...extras, buyHistory, ...baseMore];
  const moreBadge = limited
    ? 0
    : (kitchen.show ? kitchen.count : 0) + (floor.show ? floor.running : 0);
  const visiblePrimary = primary.filter((item) => hasNavPermission(permissions, item.permission));
  const visibleMore = more.filter((item) => hasNavPermission(permissions, item.permission));

  function go(href: string) {
    setMoreOpen(false);
    router.push(href as Parameters<typeof router.push>[0]);
  }

  const floorNotice =
    floor.show && floor.noticeAt !== null && active !== 'floor' ? (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={strings.floor.noticeLabel}
        onPress={() => {
          dismissFloorNotice();
          go('/floor');
        }}
        style={[styles.notice, isWide ? styles.noticeWide : { top: insets.top + spacing.sm }]}
      >
        <Icon name="floor" size={20} colour={colours.card} />
        <Body style={styles.noticeText}>{strings.floor.noticeLabel}</Body>
      </Pressable>
    ) : null;
  const notice =
    kitchen.show && kitchen.noticeAt !== null && active !== 'kitchen' ? (
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={strings.kitchen.noticeLabel}
        onPress={() => {
          dismissNotice();
          go('/kitchen');
        }}
        style={[styles.notice, isWide ? styles.noticeWide : { top: insets.top + spacing.sm }]}
      >
        <Icon name="kitchen" size={20} colour={colours.card} />
        <Body style={styles.noticeText}>{strings.kitchen.noticeLabel}</Body>
      </Pressable>
    ) : (
      floorNotice
    );

  const sideMore = visibleMore.filter((item) => item.key !== 'buy');

  if (isWide) {
    return (
      <View style={styles.wideRoot}>
        <View style={styles.sideNav}>
          <View>
            <Wordmark size="bar" style={styles.sideWordmark} />
            {business ? (
              <View style={styles.sideBrand}>
                <BusinessMark name={business.name} logo={business.logo} />
                <Body style={styles.sideBrandName} numberOfLines={1}>
                  {business.name}
                </Body>
              </View>
            ) : null}
            {user ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={strings.profileSheet.openLabel}
                onPress={() => setProfileOpen(true)}
                style={styles.sideUserBlock}
              >
                <Avatar name={user.name} size={36} />
                <View style={styles.sideUserText}>
                  <Body style={styles.sideUserName} numberOfLines={1}>
                    {user.name}
                  </Body>
                  {business ? (
                    <Small style={styles.sideUserRole} numberOfLines={1}>
                      {roleLabel(business.role ?? '', business.business_type)}
                    </Small>
                  ) : null}
                </View>
              </Pressable>
            ) : null}
          </View>
          {/* The list scrolls on its own when it is taller than the window, so no item is ever cut
              off; the business and account block above and Settings below stay in view. */}
          <ScrollView style={styles.sideScroll} contentContainerStyle={styles.sideList}>
            {visiblePrimary.map((item) => (
              <SideNavItem key={item.key} item={item} active={active === item.key} onPress={go} />
            ))}
            {sideMore.some((item) => item.key !== 'settings') ? (
              <View style={styles.sideDivider} />
            ) : null}
            {sideMore
              .filter((item) => item.key !== 'settings')
              .map((item) => (
                <SideNavItem key={item.key} item={item} active={active === item.key} onPress={go} />
              ))}
          </ScrollView>
          {sideMore.some((item) => item.key === 'settings') ? (
            <View style={styles.sideBottom}>
              {sideMore
                .filter((item) => item.key === 'settings')
                .map((item) => (
                  <SideNavItem
                    key={item.key}
                    item={item}
                    active={active === item.key}
                    onPress={go}
                  />
                ))}
            </View>
          ) : null}
        </View>
        <View style={styles.wideContent}>{children}</View>
        {notice}
        <ProfileSheet visible={profileOpen} onClose={() => setProfileOpen(false)} />
      </View>
    );
  }

  return (
    <View style={styles.root}>
      <View style={[styles.topBar, { paddingTop: insets.top + spacing.sm }]}>
        {business ? (
          <View style={styles.topBarBrand}>
            <BusinessMark name={business.name} logo={business.logo} />
            <Body style={styles.topBarBrandName} numberOfLines={1}>
              {business.name}
            </Body>
          </View>
        ) : (
          <Body style={styles.topBarBrandName} numberOfLines={1}>
            {strings.app.wordmark}
          </Body>
        )}
        {user ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={strings.profileSheet.openLabel}
            onPress={() => (visibleMore.length > 0 ? setMoreOpen(true) : setProfileOpen(true))}
            style={styles.avatarBtn}
          >
            <Avatar name={user.name} size={36} />
            {moreBadge > 0 ? <Badge count={moreBadge} /> : null}
          </Pressable>
        ) : null}
      </View>
      <View style={styles.content}>{children}</View>
      {notice}
      <View style={[styles.bottomNav, { paddingBottom: spacing.sm + insets.bottom }]}>
        {visiblePrimary.map((item) => (
          <BottomNavItem key={item.key} item={item} active={active === item.key} onPress={go} />
        ))}
      </View>
      <Sheet visible={moreOpen} onClose={() => setMoreOpen(false)} title={strings.nav.more}>
        <View style={styles.moreList}>
          {user ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={strings.profileSheet.openLabel}
              onPress={() => {
                setMoreOpen(false);
                setProfileOpen(true);
              }}
              style={styles.moreItem}
            >
              <Avatar name={user.name} size={36} />
              <View style={styles.sideUserText}>
                <Body style={styles.moreLabel} numberOfLines={1}>
                  {user.name}
                </Body>
                {business ? (
                  <Small style={styles.sideUserRole} numberOfLines={1}>
                    {roleLabel(business.role ?? '', business.business_type)}
                  </Small>
                ) : null}
              </View>
              <Icon name="chevronRight" size={20} colour={colours.muted} />
            </Pressable>
          ) : null}
          {visibleMore.map((item) => (
            <Pressable
              key={item.key}
              accessibilityRole="button"
              onPress={() => go(item.href)}
              style={styles.moreItem}
            >
              <View style={styles.moreIcon}>
                <Icon name={item.icon} size={20} colour={colours.primary} />
              </View>
              <Body style={styles.moreLabel}>{item.label}</Body>
              {item.badge ? <Badge count={item.badge} inline /> : null}
              <Icon name="chevronRight" size={20} colour={colours.muted} />
            </Pressable>
          ))}
        </View>
      </Sheet>
      <ProfileSheet visible={profileOpen} onClose={() => setProfileOpen(false)} />
    </View>
  );
}

function BottomNavItem({
  item,
  active,
  onPress,
}: {
  item: NavItem;
  active: boolean;
  onPress: (href: string) => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={item.label}
      onPress={() => onPress(item.href)}
      style={styles.navItem}
    >
      <View>
        <Icon name={item.icon} size={22} colour={active ? colours.primary : colours.muted} />
        {item.badge ? <Badge count={item.badge} /> : null}
      </View>
      <Small style={active ? styles.navLabelActive : styles.navLabel}>{item.label}</Small>
    </Pressable>
  );
}

function SideNavItem({
  item,
  active,
  onPress,
}: {
  item: NavItem;
  active: boolean;
  onPress: (href: string) => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      onPress={() => onPress(item.href)}
      style={[styles.sideItem, active ? styles.sideItemActive : null]}
    >
      <Icon name={item.icon} size={22} colour={active ? colours.primary : colours.text} />
      <Body style={active ? styles.sideLabelActive : styles.sideLabel}>{item.label}</Body>
      {item.badge ? <Badge count={item.badge} inline /> : null}
    </Pressable>
  );
}

function Badge({ count, inline }: { count: number; inline?: boolean }) {
  return (
    <View
      accessibilityLabel={strings.kitchen.openCount(count)}
      style={[styles.badge, inline ? styles.badgeInline : null]}
    >
      <Small style={styles.badgeText}>{badgeText(count)}</Small>
    </View>
  );
}

const SIDE_WIDTH = NAV_SIDE_WIDTH;
const BOTTOM_NAV_HEIGHT = 64;

const styles = StyleSheet.create({
  badge: {
    position: 'absolute',
    top: -6,
    right: -12,
    minWidth: 20,
    height: 20,
    borderRadius: 10,
    paddingHorizontal: 5,
    backgroundColor: colours.danger,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgeInline: { position: 'relative', top: 0, right: 0 },
  badgeText: {
    color: colours.card,
    fontFamily: fonts.bodyExtraBold,
    fontSize: type.xs,
    lineHeight: 14,
  },
  notice: {
    position: 'absolute',
    left: spacing.lg,
    right: spacing.lg,
    zIndex: 50,
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    borderRadius: radii.md,
    backgroundColor: colours.primary,
  },
  // On a laptop a notice sits at the bottom of the work area, beside the side menu, clear of the page
  // title and the actions at the top and the pinned buttons at the right.
  noticeWide: {
    left: NAV_SIDE_WIDTH + spacing.xl,
    right: undefined,
    bottom: spacing.xl,
    width: 360,
  },
  noticeText: { color: colours.card, fontFamily: fonts.bodyExtraBold, flex: 1 },
  root: {
    flex: 1,
  },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.sm,
    backgroundColor: colours.card,
    borderBottomWidth: 2,
    borderBottomColor: colours.mint,
  },
  topBarBrand: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    minWidth: 0,
  },
  topBarBrandName: {
    flex: 1,
    minWidth: 0,
    fontFamily: fonts.headingBold,
    fontSize: type.lg,
  },
  businessMarkImage: {
    width: BUSINESS_MARK_SIZE,
    height: BUSINESS_MARK_SIZE,
    borderRadius: radii.sm,
  },
  businessMarkInitial: {
    width: BUSINESS_MARK_SIZE,
    height: BUSINESS_MARK_SIZE,
    borderRadius: radii.sm,
    backgroundColor: colours.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  businessMarkInitialText: {
    color: colours.card,
    fontFamily: fonts.bodyExtraBold,
  },
  avatarBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
  content: {
    flex: 1,
    paddingBottom: BOTTOM_NAV_HEIGHT,
  },
  bottomNav: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    minHeight: BOTTOM_NAV_HEIGHT,
    flexDirection: 'row',
    backgroundColor: colours.card,
    borderTopWidth: 2,
    borderTopColor: colours.mint,
    paddingTop: spacing.sm,
  },
  navItem: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 2,
    minHeight: 44,
  },
  navLabel: {
    color: colours.muted,
    fontFamily: fonts.bodyExtraBold,
  },
  navLabelActive: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
  },
  moreList: {
    gap: spacing.sm,
  },
  moreItem: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    minHeight: 58,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
  },
  moreIcon: {
    width: 44,
    height: 44,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  moreLabel: {
    flex: 1,
    fontFamily: fonts.bodyExtraBold,
  },
  wideRoot: {
    flex: 1,
    flexDirection: 'row',
  },
  sideNav: {
    width: SIDE_WIDTH,
    borderRightWidth: 2,
    borderRightColor: colours.mint,
    backgroundColor: colours.card,
    padding: spacing.lg,
    gap: spacing.xs,
    // Bounded to the window so the list below can scroll inside it.
    minHeight: 0,
  },
  sideDivider: {
    height: 1,
    backgroundColor: colours.mint,
    marginVertical: spacing.sm,
  },
  sideScroll: {
    flex: 1,
    minHeight: 0,
  },
  sideList: {
    gap: spacing.xs,
  },
  sideBottom: {
    borderTopWidth: 2,
    borderTopColor: colours.mint,
    paddingTop: spacing.sm,
  },
  sideWordmark: {
    marginLeft: spacing.sm,
    marginBottom: spacing.lg,
  },
  sideBrand: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingHorizontal: spacing.sm,
    marginBottom: spacing.md,
  },
  sideBrandName: {
    flex: 1,
    minWidth: 0,
    fontFamily: fonts.headingBold,
    fontSize: type.lg,
  },
  sideUserBlock: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    minHeight: 50,
    borderRadius: radii.md,
    paddingHorizontal: spacing.sm,
    marginBottom: spacing.md,
  },
  sideUserText: {
    flex: 1,
    minWidth: 0,
  },
  sideUserName: {
    fontFamily: fonts.bodyExtraBold,
  },
  sideUserRole: {
    color: colours.muted,
  },
  sideItem: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    minHeight: 50,
    borderRadius: radii.md,
    paddingHorizontal: spacing.sm,
  },
  sideItemActive: {
    backgroundColor: colours.mint,
  },
  sideLabel: {
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
  },
  sideLabelActive: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
  },
  wideContent: {
    flex: 1,
    minWidth: 0,
  },
});
