import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../src/api/client';
import type { CountImport, MappingColumns, MappingDraft } from '../src/api/countImports';
import { useAuth } from '../src/auth/AuthContext';
import { can } from '../src/auth/permissions';
import { MappingStage } from '../src/countImport/MappingStage';
import { ReviewStage } from '../src/countImport/ReviewStage';
import { reviewStorage } from '../src/countImport/reviewStore';
import { countImportStorage } from '../src/countImport/importStore';
import { pickFiles } from '../src/forms/filePicker';
import { resizeImageForUpload, validateImageType } from '../src/forms/menuFileValidation';
import { strings } from '../src/strings';
import { colours, fonts, radii, spacing } from '../src/theme/tokens';
import { Body, Button, ConfirmDialog, Heading, Icon, NoAccess, Screen, Small } from '../src/ui';
import { MIN_TOUCH_TARGET } from '../src/ui/constants';

const s = strings.importCount;

const POLL_MS = 2000;
const SLOW_AFTER_MS = 30_000;
const TOO_LONG_AFTER_MS = 180_000;
const MAX_PHOTO_BYTES = 10 * 1024 * 1024;
const MAX_PHOTOS = 8; // pictures of one sheet in one import (the server allows the same)
const MAX_SHEET_BYTES = 2 * 1024 * 1024;

type Mode = 'photo' | 'file';
type Problem = 'wrong_type' | 'too_big' | 'too_many_rows' | 'nothing_found';

type Stage =
  | { kind: 'loading' }
  | { kind: 'choice' }
  | { kind: 'photoStart' }
  | { kind: 'fileStart' }
  | { kind: 'badFile'; mode: Mode; problem: Problem }
  | { kind: 'preview'; pages: { file: File; url: string }[] }
  | { kind: 'uploading' }
  | { kind: 'mapping'; imp: CountImport; error: string | null }
  | { kind: 'reading'; imp: CountImport }
  | { kind: 'failed'; code: string; reason: string; mode: Mode }
  | { kind: 'ready'; imp: CountImport };

/** Step SC-6: Import a stock count, part 1 — one route running the stage machine (choice, photo or
 * file path, column mapping, reading, failures, "N lines read"). Part 2 swaps `ReadyStage` for the
 * review. Leaving the flow DELETEs the import so nothing is left half done. */
export default function ImportCount() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const params = useLocalSearchParams<{ returnTo?: string }>();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  const fromStarting = params.returnTo === 'count';
  const backPath = fromStarting ? '/count' : '/counts';
  const handPath = '/count';
  // Counting by hand needs counts.create (a Manager has counts.import only).
  const canCountByHand = can(permissions, 'counts.create');
  const isOwner = business?.role === 'owner';

  const [stage, setStage] = useState<Stage>({ kind: 'loading' });
  const [now, setNow] = useState(() => Date.now());
  const [stopVisible, setStopVisible] = useState(false);
  const [leaveVisible, setLeaveVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [templateState, setTemplateState] = useState<'idle' | 'busy' | 'done' | 'failed'>('idle');
  const uploadingRef = useRef(false);

  const toChoice = useCallback(() => setStage({ kind: 'choice' }), []);

  // Show whatever state an import is in (also used to resume after a reload).
  const showImport = useCallback(
    async (imp: CountImport) => {
      if (!business) return;
      if (imp.status === 'ready') setStage({ kind: 'ready', imp });
      else if (imp.status === 'needs_mapping') setStage({ kind: 'mapping', imp, error: null });
      else if (imp.status === 'queued' || imp.status === 'reading') {
        setNow(Date.now());
        setStage({ kind: 'reading', imp });
      } else {
        await countImportStorage.clear(business.id);
        if (imp.status === 'failed') {
          setStage({
            kind: 'failed',
            code: imp.error_code,
            reason: imp.error_reason,
            mode: imp.source === 'excel' ? 'file' : 'photo',
          });
        } else {
          toChoice();
        }
      }
    },
    [business, toChoice],
  );

  useEffect(() => {
    if (!business) return;
    let cancelled = false;
    (async () => {
      const savedId = await countImportStorage.load(business.id);
      if (savedId === null) {
        if (!cancelled) toChoice();
        return;
      }
      try {
        const imp = await authedFetch<CountImport>(
          `/businesses/${business.id}/stock-count-imports/${savedId}/`,
        );
        if (!cancelled) await showImport(imp);
      } catch {
        await countImportStorage.clear(business.id);
        if (!cancelled) toChoice();
      }
    })();
    return () => {
      cancelled = true;
    };
    // Once per business.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [business?.id]);

  // Poll while a photo is being read.
  const readingId = stage.kind === 'reading' ? stage.imp.id : null;
  useEffect(() => {
    if (readingId === null || !business) return;
    let stopped = false;
    const tick = async () => {
      setNow(Date.now());
      try {
        const imp = await authedFetch<CountImport>(
          `/businesses/${business.id}/stock-count-imports/${readingId}/`,
        );
        if (stopped) return;
        if (imp.status !== 'queued' && imp.status !== 'reading') await showImport(imp);
      } catch {
        // A blip: the next tick tries again.
      }
    };
    const timer = setInterval(tick, POLL_MS);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [readingId, business, authedFetch, showImport]);

  /** Photos of the sheet, one or several (a long sheet is photographed in pages). The camera takes
   * one at a time; the gallery picker takes many. Each one is added after the ones already chosen. */
  async function choosePhoto(camera: boolean, existing: { file: File; url: string }[] = []) {
    const files = await pickFiles({
      accept: 'image/jpeg,image/png,image/webp',
      capture: camera ? 'environment' : undefined,
      multiple: !camera,
    });
    if (files.length === 0) {
      if (existing.length > 0) setStage({ kind: 'preview', pages: existing });
      return;
    }
    const pages = [...existing];
    for (const file of files) {
      if (validateImageType(file) || file.size > MAX_PHOTO_BYTES) {
        pages.forEach((page) => URL.revokeObjectURL(page.url));
        setStage({
          kind: 'badFile',
          mode: 'photo',
          problem: validateImageType(file) ? 'wrong_type' : 'too_big',
        });
        return;
      }
      if (pages.length < MAX_PHOTOS) pages.push({ file, url: URL.createObjectURL(file) });
    }
    setStage({ kind: 'preview', pages });
  }

  async function chooseSheetFile() {
    const files = await pickFiles({ accept: '.xlsx,.csv' });
    const file = files[0];
    if (!file) return;
    const name = file.name.toLowerCase();
    if (!name.endsWith('.xlsx') && !name.endsWith('.csv')) {
      setStage({ kind: 'badFile', mode: 'file', problem: 'wrong_type' });
      return;
    }
    if (file.size > MAX_SHEET_BYTES) {
      setStage({ kind: 'badFile', mode: 'file', problem: 'too_big' });
      return;
    }
    await upload([file], 'file');
  }

  function dropPreview() {
    if (stage.kind === 'preview') stage.pages.forEach((page) => URL.revokeObjectURL(page.url));
  }

  async function upload(files: File[], mode: Mode) {
    if (!business || uploadingRef.current) return;
    uploadingRef.current = true;
    setStage({ kind: 'uploading' });
    try {
      const toSend = mode === 'photo' ? await Promise.all(files.map(resizeImageForUpload)) : files;
      const form = new FormData();
      // The pages go in the order they were added: that is the order the sheet is read in.
      toSend.forEach((file) => form.append('file', file, file.name));
      const imp = await authedFetch<CountImport>(
        `/businesses/${business.id}/stock-count-imports/`,
        {
          method: 'POST',
          body: form,
        },
      );
      if (imp.status !== 'failed') await countImportStorage.save(business.id, imp.id);
      await showImport(imp);
    } catch (err) {
      const code = err instanceof ApiError ? err.code : undefined;
      if (code === 'WRONG_FILE_TYPE' || code === 'INVALID_FILE') {
        setStage({ kind: 'badFile', mode, problem: 'wrong_type' });
      } else if (code === 'TOO_MANY_PHOTOS') {
        setStage({ kind: 'badFile', mode, problem: 'too_big' });
      } else if (code === 'TOO_BIG') {
        setStage({ kind: 'badFile', mode, problem: 'too_big' });
      } else if (code === 'TOO_MANY_ROWS') {
        setStage({ kind: 'badFile', mode, problem: 'too_many_rows' });
      } else if (code === 'NOTHING_FOUND') {
        setStage({ kind: 'badFile', mode, problem: 'nothing_found' });
      } else {
        setStage({ kind: 'failed', code: 'UPLOAD', reason: '', mode });
      }
    } finally {
      uploadingRef.current = false;
    }
  }

  async function continueMapping(
    imp: CountImport,
    body: { sheet: string; header_row: number; columns: MappingColumns },
  ) {
    if (!business) return;
    setBusy(true);
    try {
      const next = await authedFetch<CountImport>(
        `/businesses/${business.id}/stock-count-imports/${imp.id}/mapping/`,
        { method: 'POST', body },
      );
      await showImport(next);
    } catch (err) {
      const code = err instanceof ApiError ? err.code : undefined;
      const message =
        code === 'MISSING_COLUMNS'
          ? s.mapping.missingColumns
          : code === 'NOTHING_FOUND'
            ? s.mapping.nothingUnder
            : s.uploadFailed.body;
      setStage({ kind: 'mapping', imp, error: message });
    } finally {
      setBusy(false);
    }
  }

  async function downloadTemplate() {
    if (!business) return;
    setTemplateState('busy');
    try {
      // The template needs the login token, so it is fetched with it and saved as a blob.
      const blob = await authedFetch<Blob>(`/businesses/${business.id}/stock-count-template/`, {
        responseType: 'blob',
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'EasyKharcha-stock-count.xlsx';
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setTemplateState('done');
    } catch {
      setTemplateState('failed');
    }
  }

  /** Leaves the flow: an import that exists is deleted (photo and draft with it). */
  async function leave(next: 'back' | 'hand' | 'choice' | 'photo') {
    if (!business) return;
    setBusy(true);
    const id =
      stage.kind === 'reading' || stage.kind === 'mapping' || stage.kind === 'ready'
        ? stage.imp.id
        : null;
    if (id !== null) {
      try {
        await authedFetch(`/businesses/${business.id}/stock-count-imports/${id}/`, {
          method: 'DELETE',
        });
      } catch {
        // The unconfirmed import is cleaned up on its own later.
      }
    }
    await countImportStorage.clear(business.id);
    if (id !== null) await reviewStorage.clear(id);
    setBusy(false);
    setStopVisible(false);
    setLeaveVisible(false);
    if (next === 'back') router.replace(backPath);
    else if (next === 'hand') router.replace(handPath);
    else if (next === 'photo') setStage({ kind: 'photoStart' });
    else toChoice();
  }

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) return <Redirect href="/login" />;
  if (!can(permissions, 'counts.import') || !business) {
    return (
      <Screen>
        <Header title={s.title} onBack={() => router.replace(backPath)} />
        <NoAccess />
      </Screen>
    );
  }

  const elapsed = stage.kind === 'reading' ? now - Date.parse(stage.imp.created_at) : 0;

  switch (stage.kind) {
    case 'loading':
      return (
        <Screen>
          <View style={styles.center}>
            <ActivityIndicator color={colours.primary} />
          </View>
        </Screen>
      );

    case 'choice':
      return (
        <Screen>
          <View style={styles.page}>
            <Header title={s.title} onBack={() => router.replace(backPath)} />
            <Small style={styles.muted}>{s.subtitle}</Small>
            <ChoiceCard
              icon="camera"
              title={s.photoCard.title}
              body={s.photoCard.body}
              onPress={() => setStage({ kind: 'photoStart' })}
            />
            <ChoiceCard
              icon="document"
              title={s.fileCard.title}
              body={s.fileCard.body}
              onPress={() => setStage({ kind: 'fileStart' })}
            />
            <Button
              label={templateState === 'busy' ? s.templateBusy : s.template}
              variant="link"
              onPress={downloadTemplate}
              disabled={templateState === 'busy'}
            />
            <TemplateNote state={templateState} />
            <Small style={styles.muted}>{s.choiceTip}</Small>
            <Button label={s.back} variant="secondary" onPress={() => router.replace(backPath)} />
          </View>
        </Screen>
      );

    case 'photoStart':
      return (
        <Screen>
          <View style={styles.page}>
            <Header title={s.photoStart.title} onBack={toChoice} />
            <Small style={styles.muted}>{s.photoStart.subtitle}</Small>
            <View style={styles.card}>
              <Body style={styles.bold}>{s.photoStart.tipsTitle}</Body>
              {s.photoStart.tips.map((tip, index) => (
                <View key={tip} style={styles.row}>
                  <View style={styles.tipNo}>
                    <Small style={styles.tipNoText}>{index + 1}</Small>
                  </View>
                  <Small style={styles.flex}>{tip}</Small>
                </View>
              ))}
            </View>
            <Button label={s.photoStart.take} variant="primary" onPress={() => choosePhoto(true)} />
            <Button
              label={s.photoStart.choose}
              variant="secondary"
              onPress={() => choosePhoto(false)}
            />
            <Button label={s.back} variant="secondary" onPress={toChoice} />
          </View>
        </Screen>
      );

    case 'fileStart':
      return (
        <Screen>
          <View style={styles.page}>
            <Header title={s.fileStart.title} onBack={toChoice} />
            <Small style={styles.muted}>{s.fileStart.subtitle}</Small>
            <View style={styles.card}>
              <Small>{s.fileStart.supported}</Small>
            </View>
            <Button label={s.fileStart.choose} variant="primary" onPress={chooseSheetFile} />
            <Button
              label={templateState === 'busy' ? s.templateBusy : s.template}
              variant="secondary"
              onPress={downloadTemplate}
              disabled={templateState === 'busy'}
            />
            <TemplateNote state={templateState} />
            <Small style={styles.muted}>{s.fileStart.note}</Small>
            <Button label={s.back} variant="secondary" onPress={toChoice} />
          </View>
        </Screen>
      );

    case 'badFile': {
      const copy =
        stage.problem === 'too_many_rows'
          ? s.tooManyRows
          : stage.problem === 'nothing_found'
            ? s.nothingFound
            : stage.mode === 'photo'
              ? stage.problem === 'too_big'
                ? s.tooBigPhoto
                : s.wrongPhoto
              : stage.problem === 'too_big'
                ? s.tooBigFile
                : s.wrongFile;
      const action = 'action' in copy ? copy.action : '';
      return (
        <Screen>
          <View style={styles.page}>
            <Notice icon="warning" title={copy.title} body={copy.body} />
            <Button
              label={action}
              variant="primary"
              onPress={() =>
                setStage({ kind: stage.mode === 'photo' ? 'photoStart' : 'fileStart' })
              }
            />
            <Button label={s.back} variant="secondary" onPress={toChoice} />
          </View>
        </Screen>
      );
    }

    case 'preview':
      return (
        <Screen>
          <View style={styles.page}>
            <Header
              title={s.preview.title}
              onBack={() => {
                dropPreview();
                setStage({ kind: 'photoStart' });
              }}
            />
            <Small style={styles.muted}>{s.preview.body}</Small>
            {stage.pages.map((page, index) => (
              <View key={page.url} style={styles.previewBox}>
                <View style={styles.row}>
                  <Body style={[styles.bold, styles.flex]}>{s.preview.page(index + 1)}</Body>
                  {stage.pages.length > 1 ? (
                    <Button
                      label={s.preview.remove}
                      variant="link"
                      onPress={() => {
                        URL.revokeObjectURL(page.url);
                        setStage({
                          kind: 'preview',
                          pages: stage.pages.filter((p) => p !== page),
                        });
                      }}
                    />
                  ) : null}
                </View>
                {React.createElement('img', {
                  src: page.url,
                  alt: s.preview.alt(index + 1),
                  style: { maxWidth: '100%', maxHeight: 360, objectFit: 'contain' },
                })}
              </View>
            ))}
            <Button
              label={s.preview.use(stage.pages.length)}
              variant="primary"
              onPress={() => {
                const files = stage.pages.map((page) => page.file);
                dropPreview();
                void upload(files, 'photo');
              }}
            />
            {stage.pages.length < MAX_PHOTOS ? (
              <Button
                label={s.preview.addMore}
                variant="secondary"
                onPress={() => void choosePhoto(false, stage.pages)}
              />
            ) : (
              <Small style={styles.muted}>{s.preview.tooMany}</Small>
            )}
            <Button
              label={s.preview.retake}
              variant="secondary"
              onPress={() => {
                dropPreview();
                setStage({ kind: 'photoStart' });
              }}
            />
          </View>
        </Screen>
      );

    case 'uploading':
      return (
        <Screen>
          <View style={styles.center}>
            <ActivityIndicator color={colours.primary} />
            <Heading level={2}>{s.uploading.title}</Heading>
            <Body style={styles.muted}>{s.uploading.body}</Body>
          </View>
        </Screen>
      );

    case 'mapping':
      return (
        <Screen>
          <MappingStage
            draft={stage.imp.draft as MappingDraft}
            busy={busy}
            error={stage.error}
            onContinue={(body) => continueMapping(stage.imp, body)}
            onBack={() => leave('choice')}
          />
        </Screen>
      );

    case 'reading': {
      const tooLong = elapsed >= TOO_LONG_AFTER_MS;
      const slow = elapsed >= SLOW_AFTER_MS;
      return (
        <Screen>
          <View style={styles.center}>
            {tooLong ? (
              <>
                <Heading level={2}>{s.tooLong.title}</Heading>
                <Body style={styles.muted}>{s.tooLong.body}</Body>
                <Button label={s.tryAgain} variant="primary" onPress={() => leave('photo')} />
                {canCountByHand ? (
                  <Button label={s.countByHand} variant="secondary" onPress={() => leave('hand')} />
                ) : null}
              </>
            ) : slow ? (
              <>
                <Heading level={2}>{s.slow.title}</Heading>
                <Body style={styles.muted}>{s.slow.body}</Body>
                <Button label={s.slow.wait} variant="primary" onPress={() => setNow(Date.now())} />
                {canCountByHand ? (
                  <Button label={s.countByHand} variant="secondary" onPress={() => leave('hand')} />
                ) : null}
                <Button
                  label={s.reading.cancel}
                  variant="secondary"
                  onPress={() => setStopVisible(true)}
                />
              </>
            ) : (
              <>
                <ActivityIndicator color={colours.primary} />
                <Heading level={2}>{s.reading.title}</Heading>
                <Body style={styles.muted}>{s.reading.body}</Body>
                <Button
                  label={s.reading.cancel}
                  variant="secondary"
                  onPress={() => setStopVisible(true)}
                />
              </>
            )}
          </View>
          <ConfirmDialog
            visible={stopVisible}
            title={s.stop.title}
            body={s.stop.body}
            confirmLabel={s.stop.yes}
            cancelLabel={s.stop.no}
            confirmLoading={busy}
            onConfirm={() => leave('back')}
            onCancel={() => setStopVisible(false)}
          />
        </Screen>
      );
    }

    case 'failed': {
      if (stage.code === 'DAILY_LIMIT') {
        return (
          <Screen>
            <View style={styles.page}>
              <Notice icon="info" title={s.dailyLimit.title} body={s.dailyLimit.body} />
              {canCountByHand ? (
                <Button label={s.countByHand} variant="primary" onPress={() => leave('hand')} />
              ) : null}
              <Button label={s.dailyLimit.done} variant="secondary" onPress={() => leave('back')} />
            </View>
          </Screen>
        );
      }
      if (stage.code === 'NOT_READABLE') {
        const tip = s.notReadable.tips[stage.reason];
        return (
          <Screen>
            <View style={styles.page}>
              <Notice icon="warning" title={s.notReadable.title} body={tip ?? s.notReadable.lead} />
              <Button
                label={s.notReadable.retake}
                variant="primary"
                onPress={() => setStage({ kind: 'photoStart' })}
              />
              {canCountByHand ? (
                <Button label={s.countByHand} variant="secondary" onPress={() => leave('hand')} />
              ) : null}
            </View>
          </Screen>
        );
      }
      if (stage.code === 'UPLOAD') {
        return (
          <Screen>
            <View style={styles.page}>
              <Notice icon="warning" title={s.uploadFailed.title} body={s.uploadFailed.body} />
              <Button
                label={s.tryAgain}
                variant="primary"
                onPress={() =>
                  setStage({ kind: stage.mode === 'photo' ? 'photoStart' : 'fileStart' })
                }
              />
              <Button label={s.back} variant="secondary" onPress={toChoice} />
            </View>
          </Screen>
        );
      }
      return (
        <Screen>
          <View style={styles.page}>
            <Notice icon="warning" title={s.failed.title} body={s.failed.body} />
            <Button label={s.tryAgain} variant="primary" onPress={toChoice} />
            {canCountByHand ? (
              <Button label={s.countByHand} variant="secondary" onPress={() => leave('hand')} />
            ) : null}
          </View>
        </Screen>
      );
    }

    case 'ready':
      return (
        <>
          <ReviewStage
            imp={stage.imp}
            businessId={business.id}
            isOwner={isOwner}
            onLeave={() => setLeaveVisible(true)}
            onContinue={(state) => {
              void reviewStorage
                .save(stage.imp.id, state)
                .then(() =>
                  router.push(
                    `/import-count-done?importId=${stage.imp.id}&returnTo=${fromStarting ? 'count' : 'counts'}`,
                  ),
                );
            }}
          />
          <ConfirmDialog
            visible={leaveVisible}
            title={s.review.leaveTitle}
            body={s.review.leaveBody}
            confirmLabel={s.review.leaveYes}
            cancelLabel={s.review.leaveNo}
            confirmLoading={busy}
            onConfirm={() => leave('back')}
            onCancel={() => setLeaveVisible(false)}
          />
        </>
      );
  }
}

function TemplateNote({ state }: { state: 'idle' | 'busy' | 'done' | 'failed' }) {
  if (state === 'done') return <Small style={styles.muted}>{s.templateDone}</Small>;
  if (state === 'failed') return <Small style={styles.errorText}>{s.templateFailed}</Small>;
  return null;
}

function ChoiceCard({
  icon,
  title,
  body,
  onPress,
}: {
  icon: 'camera' | 'document';
  title: string;
  body: string;
  onPress: () => void;
}) {
  return (
    <Pressable accessibilityRole="button" onPress={onPress} style={[styles.card, styles.choice]}>
      <View style={styles.choiceIcon}>
        <Icon name={icon} size={26} colour={colours.primary} />
      </View>
      <View style={styles.flex}>
        <Body style={styles.bold}>{title}</Body>
        <Small style={styles.muted}>{body}</Small>
      </View>
    </Pressable>
  );
}

function Header({ title, onBack }: { title: string; onBack: () => void }) {
  return (
    <View style={styles.header}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Go back"
        onPress={onBack}
        style={styles.backBtn}
      >
        <Icon name="back" size={22} colour={colours.text} />
      </Pressable>
      <View style={styles.flex}>
        <Heading level={2}>{title}</Heading>
      </View>
    </View>
  );
}

function Notice({ icon, title, body }: { icon: 'warning' | 'info'; title: string; body: string }) {
  return (
    <View style={styles.notice}>
      <View style={styles.noticeIcon}>
        <Icon name={icon} size={28} colour={colours.warning} />
      </View>
      <Heading level={2}>{title}</Heading>
      <Body style={styles.muted}>{body}</Body>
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
  page: { gap: spacing.md },
  center: { gap: spacing.md, alignItems: 'stretch', paddingVertical: spacing.xl },
  flex: { flex: 1, minWidth: 0 },
  row: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  muted: { color: colours.muted },
  errorText: { color: colours.danger },
  bold: { fontFamily: fonts.bodyExtraBold },
  header: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  backBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colours.card,
  },
  choice: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, minHeight: 72 },
  choiceIcon: {
    width: 48,
    height: 48,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tipNo: {
    width: 24,
    height: 24,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tipNoText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  previewBox: {
    alignItems: 'center',
    padding: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  notice: { alignItems: 'flex-start', gap: spacing.sm, paddingVertical: spacing.md },
  noticeIcon: {
    width: 52,
    height: 52,
    borderRadius: radii.pill,
    backgroundColor: colours.background,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
