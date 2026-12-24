import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { RowError } from '../../src/api/client';
import { ApiError } from '../../src/api/client';
import type {
  ExtractedDish,
  ExtractedSection,
  MenuScanCreateResponse,
  MenuScanDetail,
} from '../../src/api/menuScan';
import type { SellItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { pickFiles } from '../../src/forms/filePicker';
import { resizeImageForUpload } from '../../src/forms/menuFileValidation';
import { sectorCopyFor } from '../../src/sectorCopy';
import { strings } from '../../src/strings';
import {
  Banner,
  Body,
  Button,
  Checkbox,
  GroupedList,
  Heading,
  Icon,
  ReadError,
  Screen,
  Sheet,
  Small,
  SkeletonList,
  TextField,
  Toggle,
} from '../../src/ui';
import { MIN_TOUCH_TARGET } from '../../src/ui/constants';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';

const sr = strings.menuScan.review;
const sd = strings.dishForm;

type DishRow = {
  id: string;
  name: string;
  price: string;
  ticked: boolean;
  kind: ExtractedDish['kind'];
  confidence: number;
  note: string;
  variants: string[];
  /** "Bought": a ready-made item resold as it is (no recipe). Suggested by the scan, owner decides. */
  bought: boolean;
  error?: string;
};

type SectionRow = {
  id: string;
  name: string;
  dishes: DishRow[];
};

let idSeq = 0;
function nextId(): string {
  idSeq += 1;
  return `row-${idSeq}`;
}

function normaliseName(name: string): string {
  return name.trim().toLowerCase().replace(/\s+/g, ' ');
}

function sectionsFromScan(sections: ExtractedSection[]): {
  sections: SectionRow[];
  skipped: number;
  existingNames: string[];
} {
  let skipped = 0;
  const existingNames: string[] = [];
  const rows = sections.map((section) => ({
    id: nextId(),
    name: section.name,
    dishes: section.dishes
      .filter((dish) => {
        if (dish.existing) {
          skipped += 1;
          existingNames.push(dish.name);
        }
        return !dish.existing;
      })
      .map((dish) => ({
        id: nextId(),
        name: dish.name,
        price: dish.price != null ? String(dish.price) : '',
        ticked: dish.kind !== 'addon',
        kind: dish.kind,
        confidence: dish.confidence,
        note: dish.note,
        variants: dish.variants,
        bought: dish.suggested_kind === 'bought',
      })),
  }));
  return { sections: rows.filter((section) => section.dishes.length > 0), skipped, existingNames };
}

export default function MenuScanReview() {
  const router = useRouter();
  const { status, businesses, authedFetch } = useAuth();
  const params = useLocalSearchParams<{
    businessId?: string;
    scanId?: string;
    returnTo?: string;
  }>();
  const returnTo = params.returnTo === 'settings' ? 'settings' : 'onboarding';
  const business = businesses.find((b) => String(b.id) === params.businessId) ?? businesses[0];

  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [sections, setSections] = useState<SectionRow[]>([]);
  const [skippedCount, setSkippedCount] = useState(0);
  // Every scanned dish already exists: how many of them still have no recipe (null = not known yet).
  const [needRecipes, setNeedRecipes] = useState<number | null>(null);
  const [incomplete, setIncomplete] = useState(false);
  const [search, setSearch] = useState('');
  const [renaming, setRenaming] = useState<SectionRow | null>(null);
  const [renameText, setRenameText] = useState('');
  const [addingPhoto, setAddingPhoto] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  // Groups are collapsed by default once there are several, so a problem inside one has to be
  // opened for the owner to see it.
  const [expand, setExpand] = useState({ groups: [] as string[], nonce: 0 });
  const [saving, setSaving] = useState(false);
  // "Let EK suggest recipes (AI)": off every time the screen opens, so no AI call is ever a surprise.
  const [aiRecipes, setAiRecipes] = useState(false);

  const load = React.useCallback(() => {
    if (!business || !params.scanId) return;
    setLoading(true);
    setLoadFailed(false);
    authedFetch<MenuScanDetail>(`/businesses/${business.id}/ai/menu-scans/${params.scanId}/`)
      .then((detail) => {
        const built = sectionsFromScan(detail.sections ?? []);
        setSections(built.sections);
        setSkippedCount(built.skipped);
        setIncomplete(Boolean(detail.incomplete));
        setNeedRecipes(null);
        if (built.sections.length === 0 && built.skipped > 0) {
          const names = new Set(built.existingNames.map(normaliseName));
          authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/`)
            .then((items) =>
              setNeedRecipes(
                items.filter(
                  (i) =>
                    names.has(normaliseName(i.name)) &&
                    i.ingredients.length === 0 &&
                    i.bases.length === 0,
                ).length,
              ),
            )
            .catch(() => setNeedRecipes(0));
        }
      })
      .catch(() => setLoadFailed(true))
      .finally(() => setLoading(false));
  }, [business, params.scanId, authedFetch]);

  useEffect(() => {
    load();
    // Fetches once for the scan this screen is reviewing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [business?.id, params.scanId]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut') {
    return <Redirect href="/login" />;
  }
  if (!business || !params.scanId) {
    return <Redirect href="/home" />;
  }

  const boughtSuggested = sections.reduce(
    (total, section) => total + section.dishes.filter((d) => d.bought && d.ticked).length,
    0,
  );
  const sector = sectorCopyFor(business.business_type);
  // Step O1: abandoning the review goes back to the fork now, the screen this flow was launched
  // from for onboarding (step 4 no longer offers scan/manual).
  const backPath = returnTo === 'settings' ? '/settings/sell' : '/setup/fork';

  function updateDish(sectionId: string, dishId: string, patch: Partial<DishRow>) {
    setSections((current) =>
      current.map((section) =>
        section.id !== sectionId
          ? section
          : {
              ...section,
              dishes: section.dishes.map((dish) =>
                dish.id !== dishId ? dish : { ...dish, ...patch },
              ),
            },
      ),
    );
  }

  function removeDish(sectionId: string, dishId: string) {
    setSections((current) =>
      current
        .map((section) =>
          section.id !== sectionId
            ? section
            : { ...section, dishes: section.dishes.filter((dish) => dish.id !== dishId) },
        )
        .filter((section) => section.dishes.length > 0),
    );
  }

  function toggleSection(sectionId: string, ticked: boolean) {
    setSections((current) =>
      current.map((section) =>
        section.id !== sectionId
          ? section
          : { ...section, dishes: section.dishes.map((dish) => ({ ...dish, ticked })) },
      ),
    );
  }

  function addBlankDish() {
    setSections((current) => {
      if (current.length === 0) {
        return [{ id: nextId(), name: sr.untitledSection, dishes: [newBlankDish()] }];
      }
      const [first, ...rest] = current;
      return [{ ...first, dishes: [newBlankDish(), ...first.dishes] }, ...rest];
    });
  }

  function newBlankDish(): DishRow {
    return {
      id: nextId(),
      name: '',
      price: '',
      ticked: true,
      kind: 'dish',
      confidence: 1,
      note: '',
      variants: [],
      bought: false,
    };
  }

  function openRename(section: SectionRow) {
    setRenaming(section);
    setRenameText(section.name);
  }

  function saveRename() {
    if (!renaming) return;
    const name = renameText.trim() || renaming.name;
    setSections((current) =>
      current.map((section) => (section.id === renaming.id ? { ...section, name } : section)),
    );
    setRenaming(null);
  }

  async function handleAddAnotherPhoto() {
    const files = await pickFiles({ accept: 'image/*', multiple: true });
    if (files.length === 0 || !business) return;
    setAddingPhoto(true);
    try {
      const resized = await Promise.all(files.slice(0, 6).map(resizeImageForUpload));
      const formData = new FormData();
      for (const file of resized) formData.append('images', file, file.name);
      const scan = await authedFetch<MenuScanCreateResponse>(
        `/businesses/${business.id}/ai/menu-scans/`,
        { method: 'POST', body: formData },
      );
      const detail = await pollScan(business.id, scan.id);
      mergeScan(detail);
    } catch {
      setSubmitError(sr.errors.generic);
    } finally {
      setAddingPhoto(false);
    }
  }

  async function pollScan(businessId: number, scanId: number): Promise<MenuScanDetail> {
    for (;;) {
      const detail = await authedFetch<MenuScanDetail>(
        `/businesses/${businessId}/ai/menu-scans/${scanId}/`,
      );
      if (detail.status === 'done' || detail.status === 'failed') return detail;
      await new Promise((resolve) => setTimeout(resolve, 3000));
    }
  }

  function mergeScan(detail: MenuScanDetail) {
    if (detail.status !== 'done') return;
    const existingNames = new Set<string>();
    for (const section of sections) {
      for (const dish of section.dishes) existingNames.add(normaliseName(dish.name));
    }
    setSections((current) => {
      const byName = new Map(current.map((section) => [section.name, section]));
      const order = current.map((section) => section.name);
      for (const incoming of detail.sections ?? []) {
        for (const dish of incoming.dishes) {
          const key = normaliseName(dish.name);
          if (dish.existing || existingNames.has(key)) continue;
          existingNames.add(key);
          const row: DishRow = {
            id: nextId(),
            name: dish.name,
            price: dish.price != null ? String(dish.price) : '',
            ticked: dish.kind !== 'addon',
            kind: dish.kind,
            confidence: dish.confidence,
            note: dish.note,
            variants: dish.variants,
            bought: dish.suggested_kind === 'bought',
          };
          const target = byName.get(incoming.name);
          if (target) {
            target.dishes = [...target.dishes, row];
          } else {
            const created = { id: nextId(), name: incoming.name, dishes: [row] };
            byName.set(incoming.name, created);
            order.push(incoming.name);
          }
        }
      }
      return order.map((name) => byName.get(name)).filter((s): s is SectionRow => Boolean(s));
    });
    if (detail.incomplete) setIncomplete(true);
  }

  /** Keeps the owner's choice on the scan, for reporting. Best effort: it never blocks the save. */
  async function rememberChoice(value: boolean) {
    try {
      await authedFetch(`/businesses/${business!.id}/ai/menu-scans/${params.scanId}/`, {
        method: 'PATCH',
        body: { ai_recipes: value },
      });
    } catch {
      // The dishes are saved either way.
    }
  }

  /** The same next step the done screen offers: back to Settings, or on to the setup wizard. */
  async function continueWithoutRecipes() {
    if (returnTo === 'settings') {
      router.replace('/recipes/best-sellers?returnTo=settings');
      return;
    }
    try {
      await authedFetch(`/businesses/${business!.id}/`, {
        method: 'PATCH',
        body: { onboarding_step: 2 },
      });
    } catch {
      // setup/2 works out what it needs from the business itself.
    }
    // The best sellers come first; "Do this later" there carries on to the next onboarding step.
    router.replace('/recipes/best-sellers?returnTo=onboarding');
  }

  async function handleSave() {
    const rows: { section: SectionRow; dish: DishRow }[] = [];
    for (const section of sections) {
      for (const dish of section.dishes) {
        if (dish.ticked) rows.push({ section, dish });
      }
    }
    setSubmitError(null);
    setSections((current) =>
      current.map((section) => ({
        ...section,
        dishes: section.dishes.map((dish) => ({ ...dish, error: undefined })),
      })),
    );
    if (rows.length === 0) {
      setSubmitError(sr.errors.minimumOne);
      return;
    }
    const nameErrors: Record<string, string> = {};
    const problemGroups = new Set<string>();
    let missingNames = 0;
    let missingPrices = 0;
    let firstUnpriced = '';
    for (const { section, dish } of rows) {
      if (!dish.name.trim()) {
        nameErrors[dish.id] = sr.errors.nameRequired;
        missingNames += 1;
        problemGroups.add(section.name);
      } else if (!dish.price.trim()) {
        nameErrors[dish.id] = sr.errors.priceRequired;
        missingPrices += 1;
        problemGroups.add(section.name);
        if (!firstUnpriced) firstUnpriced = dish.name.trim();
      }
    }
    if (Object.keys(nameErrors).length > 0) {
      setSections((current) =>
        current.map((section) => ({
          ...section,
          dishes: section.dishes.map((dish) => ({ ...dish, error: nameErrors[dish.id] })),
        })),
      );
      setExpand((current) => ({ groups: [...problemGroups], nonce: current.nonce + 1 }));
      // Nothing is sent: say exactly what is wrong instead of a vague "something went wrong".
      console.warn('menu scan save blocked on this screen', { missingNames, missingPrices });
      setSubmitError(
        missingPrices > 0
          ? sr.errors.pricesMissing(missingPrices, firstUnpriced)
          : sr.errors.namesMissing(missingNames),
      );
      return;
    }

    setSaving(true);
    try {
      const items = rows.map(({ section, dish }) => ({
        name: dish.name.trim(),
        selling_price: dish.price.trim(),
        group: section.name,
        item_kind: dish.bought ? 'bought' : 'made',
      }));
      const created = await authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/bulk/`, {
        method: 'POST',
        body: { items, skip_existing: true },
      });
      if (!aiRecipes) {
        // No recipes asked for: the dishes are saved ("Recipe needed" where made here) and no AI call
        // is made. On to the next step.
        await continueWithoutRecipes();
        return;
      }
      await rememberChoice(true);
      // Step EK-4c-1: the dish list is confirmed ("Looks good") — on to EK setup, which starts
      // (and polls) its own run; its stuck/failed states fall back to the done screen.
      router.replace(
        `/menu-scan/ek?businessId=${business.id}&scanId=${params.scanId}&returnTo=${returnTo}&count=${created.length}`,
      );
    } catch (err) {
      // The real cause always reaches the console, whatever the banner says.
      console.error('menu scan save failed', err);
      if (err instanceof ApiError && err.rowErrors) {
        applyRowErrors(rows, err.rowErrors);
        const bad = new Set<string>();
        for (const rowError of err.rowErrors) {
          const target = rows[rowError.row - 1];
          if (target) bad.add(target.section.name);
        }
        setExpand((current) => ({ groups: [...bad], nonce: current.nonce + 1 }));
        setSubmitError(sr.errors.rejected(err.rowErrors.length));
      } else if (err instanceof ApiError && err.kind === 'offline') {
        setSubmitError(sr.errors.offline);
      } else if (err instanceof ApiError && (err.kind === 'network' || err.kind === 'timeout')) {
        setSubmitError(sr.errors.network);
      } else if (err instanceof ApiError && err.status === 403) {
        setSubmitError(sr.errors.forbidden);
      } else {
        setSubmitError(sr.errors.generic);
      }
    } finally {
      setSaving(false);
    }
  }

  function applyRowErrors(rows: { section: SectionRow; dish: DishRow }[], rowErrors: RowError[]) {
    const errorsByDishId: Record<string, string> = {};
    for (const err of rowErrors) {
      const target = rows[err.row - 1];
      if (target) errorsByDishId[target.dish.id] = err.message;
    }
    setSections((current) =>
      current.map((section) => ({
        ...section,
        dishes: section.dishes.map((dish) => ({ ...dish, error: errorsByDishId[dish.id] })),
      })),
    );
  }

  const matchesSearch = (dish: DishRow) =>
    !search.trim() || dish.name.toLowerCase().includes(search.trim().toLowerCase());
  const visibleSections = sections
    .map((section) => ({ ...section, dishes: section.dishes.filter(matchesSearch) }))
    .filter((section) => section.dishes.length > 0);
  const groups = visibleSections.map((section) => ({ group: section.name, items: section.dishes }));
  const sectionById = new Map(sections.map((section) => [section.name, section]));

  const tickedCount = sections.reduce(
    (sum, section) => sum + section.dishes.filter((dish) => dish.ticked).length,
    0,
  );

  // Nothing new in the scan: no Add button for 0.
  const allExisting = sections.length === 0 && skippedCount > 0;

  if (loading) {
    return (
      <Screen>
        <SkeletonList count={6} height={64} />
      </Screen>
    );
  }
  if (loadFailed) {
    return (
      <Screen>
        <ReadError onRetry={load} loading={loading} />
      </Screen>
    );
  }

  return (
    <Screen
      bottomBar={
        <View style={styles.bottomBar}>
          {allExisting ? (
            needRecipes === null ? null : needRecipes > 0 ? (
              <Button
                label={sr.setUpRecipes(needRecipes, sector.sellNoun, sector.sellNounPlural)}
                onPress={() => {
                  // Asking for the recipes by name is the opt-in.
                  void rememberChoice(true);
                  router.replace(
                    `/menu-scan/ek?businessId=${business.id}&scanId=${params.scanId}&returnTo=${returnTo}&count=0`,
                  );
                }}
              />
            ) : (
              <Button label={sr.allSetUpDone} onPress={() => router.replace(backPath)} />
            )
          ) : (
            <>
              <Toggle
                value={aiRecipes}
                onChange={setAiRecipes}
                title={sr.aiRecipesTitle}
                helpText={sr.aiRecipesHelp}
              />
              <Button
                label={sr.addSelected(tickedCount, sector.sellNoun, sector.sellNounPlural)}
                onPress={handleSave}
                loading={saving}
                disabled={tickedCount === 0}
              />
            </>
          )}
          <Pressable
            accessibilityRole="link"
            onPress={() => router.replace(backPath)}
            style={styles.backLink}
          >
            <Small style={styles.backLinkText}>{sr.back}</Small>
          </Pressable>
        </View>
      }
    >
      <Heading level={1}>{sr.title(sector.sellNounPlural)}</Heading>

      {incomplete ? (
        <View style={styles.field}>
          <Banner kind="warning">{sr.incompleteBanner}</Banner>
          <Button
            label={sr.addAnotherPhoto}
            variant="secondary"
            onPress={handleAddAnotherPhoto}
            loading={addingPhoto}
          />
        </View>
      ) : null}

      {skippedCount > 0 ? <Banner kind="info">{sr.skippedExisting(skippedCount)}</Banner> : null}
      {allExisting && needRecipes === 0 ? (
        <Banner kind="info">{sr.allSetUp(sector.sellNounPlural)}</Banner>
      ) : null}
      {submitError ? <Banner kind="error">{submitError}</Banner> : null}
      {boughtSuggested > 0 ? <Banner kind="info">{sr.boughtNote(boughtSuggested)}</Banner> : null}

      <TextField
        label={sr.searchPlaceholder}
        value={search}
        onChangeText={setSearch}
        clearable
        placeholder={sr.searchPlaceholder}
      />

      <GroupedList
        groups={groups}
        expand={expand}
        getKey={(dish) => dish.id}
        countLabel={(group, items) => {
          const section = sectionById.get(group);
          const total = section?.dishes.length ?? items.length;
          const ticked = (section?.dishes ?? items).filter((d) => d.ticked).length;
          return `${ticked} of ${total}`;
        }}
        headerAccessory={(group) => {
          const section = sectionById.get(group);
          if (!section) return null;
          const allTicked = section.dishes.every((d) => d.ticked);
          return (
            <View style={styles.headerAccessory}>
              <Pressable
                accessibilityRole="button"
                onPress={() => toggleSection(section.id, !allTicked)}
              >
                <Small style={styles.selectAll}>{sr.selectAll}</Small>
              </Pressable>
              <Pressable accessibilityRole="button" onPress={() => openRename(section)}>
                <Icon name="edit" size={16} colour={colours.muted} />
              </Pressable>
            </View>
          );
        }}
        renderItem={(dish) => {
          const section = sections.find((s) => s.dishes.some((d) => d.id === dish.id));
          if (!section) return null;
          return (
            <DishRowView
              dish={dish}
              onToggle={(ticked) => updateDish(section.id, dish.id, { ticked })}
              onNameChange={(name) => updateDish(section.id, dish.id, { name })}
              onPriceChange={(price) => updateDish(section.id, dish.id, { price })}
              onBoughtChange={(bought) => updateDish(section.id, dish.id, { bought })}
              onRemove={() => removeDish(section.id, dish.id)}
            />
          );
        }}
      />

      <Pressable accessibilityRole="button" onPress={addBlankDish} style={styles.addButton}>
        <Icon name="plus" size={18} colour={colours.primary} />
        <Body style={styles.addButtonText}>{sr.addDish(sector.sellNoun)}</Body>
      </Pressable>

      <Sheet visible={Boolean(renaming)} onClose={() => setRenaming(null)} title={sr.renameSection}>
        <View style={styles.field}>
          <TextField label={sr.sectionNameLabel} value={renameText} onChangeText={setRenameText} />
          <Button label={sr.renameSection} onPress={saveRename} />
        </View>
      </Sheet>
    </Screen>
  );
}

function DishRowView({
  dish,
  onToggle,
  onNameChange,
  onPriceChange,
  onBoughtChange,
  onRemove,
}: {
  dish: DishRow;
  onToggle: (ticked: boolean) => void;
  onNameChange: (name: string) => void;
  onPriceChange: (price: string) => void;
  onBoughtChange: (bought: boolean) => void;
  onRemove: () => void;
}) {
  const needsCheck = dish.confidence < 0.8 || Boolean(dish.note);
  const dishLabel = dish.name || sr.untitledDish;
  return (
    <View style={styles.row}>
      <View style={styles.rowCheckbox}>
        <Checkbox
          checked={dish.ticked}
          onChange={onToggle}
          title=""
          accessibilityLabel={dishLabel}
        />
      </View>
      <View style={styles.rowFields}>
        <View style={styles.rowFieldsLine}>
          <View style={styles.rowName}>
            <TextField
              label={sd.nameLabel}
              accessibilityLabel={`${sd.nameLabel} — ${dishLabel}`}
              value={dish.name}
              onChangeText={onNameChange}
              error={dish.error}
              wrap
            />
          </View>
          <View style={styles.rowPrice}>
            <TextField
              label={sd.priceLabel}
              accessibilityLabel={`${sd.priceLabel} — ${dishLabel}`}
              value={dish.price}
              onChangeText={onPriceChange}
              keyboardType="decimal-pad"
            />
          </View>
        </View>
        <View style={styles.kindRow} accessibilityRole="radiogroup">
          {(
            [
              [false, sr.madeHere],
              [true, sr.bought],
            ] as const
          ).map(([value, text]) => {
            const on = dish.bought === value;
            return (
              <Pressable
                key={text}
                accessibilityRole="radio"
                accessibilityState={{ selected: on }}
                accessibilityLabel={`${text} — ${dishLabel}`}
                onPress={() => onBoughtChange(value)}
                style={[styles.kindOption, on && styles.kindOptionOn]}
              >
                <Small style={[styles.kindText, on && styles.kindTextOn]}>{text}</Small>
              </Pressable>
            );
          })}
        </View>
        {needsCheck ? (
          <View style={styles.chip}>
            <Small style={styles.chipText}>{sr.checkThisChip}</Small>
          </View>
        ) : null}
      </View>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${sr.remove} ${dish.name || sr.untitledDish}`}
        onPress={onRemove}
        style={styles.rowDelete}
      >
        <Icon name="delete" size={18} colour={colours.danger} />
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  field: {
    gap: spacing.sm,
  },
  headerAccessory: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
  },
  selectAll: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.sm,
  },
  rowCheckbox: {
    paddingTop: spacing.sm,
  },
  kindRow: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  kindOption: {
    minHeight: 44,
    minWidth: 96,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  kindOptionOn: {
    borderColor: colours.primary,
    backgroundColor: colours.mint,
  },
  kindText: {
    fontFamily: fonts.bodyBold,
  },
  kindTextOn: {
    fontFamily: fonts.bodyExtraBold,
  },
  rowFields: {
    flex: 1,
    gap: spacing.xs,
  },
  // The name gets the full line on a phone (price drops below) so a long dish name is never cut.
  rowFieldsLine: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  rowName: {
    flexGrow: 2,
    flexBasis: 220,
    minWidth: 0,
  },
  rowPrice: {
    flexGrow: 1,
    flexBasis: 90,
    minWidth: 0,
  },
  rowDelete: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
  chip: {
    alignSelf: 'flex-start',
    backgroundColor: colours.warning,
    borderRadius: radii.pill,
    paddingHorizontal: spacing.sm,
    paddingVertical: 2,
  },
  chipText: {
    color: colours.card,
    fontFamily: fonts.bodyExtraBold,
  },
  addButton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
    minHeight: MIN_TOUCH_TARGET,
    borderWidth: 2,
    borderColor: colours.primary,
    borderRadius: radii.pill,
  },
  addButtonText: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
  },
  bottomBar: {
    backgroundColor: colours.card,
    borderTopWidth: 2,
    borderTopColor: colours.mint,
    padding: spacing.md,
    gap: spacing.sm,
  },
  backLink: {
    alignItems: 'center',
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
  },
  backLinkText: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
});
