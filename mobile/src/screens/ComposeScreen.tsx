import { useState } from 'react';
import { KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import * as Contacts from 'expo-contacts';
import { amountInput, availableNetworks, localPhone, money, normalizePhone, parseAmount, total, validateRecipient } from '../domain';
import type { RecipientForm } from '../domain';
import { strings as s } from '../strings';
import { brand, useTheme } from '../theme';
import { Button, Card, Chip, Copy, Field, Icon, IconButton, NetworkLabel, Notice, Page, styles } from '../ui';
import type { RecentRecipient, Recipient } from '../types';
import type { WalletState } from '../useWallet';
import { messageFor } from '../useWallet';
import { usePrivateViewVisible } from '../privacy';
import { Columns, useLayout } from '../layout';

const emptyForm: RecipientForm = { phone: '', name: '', network: '', amount: '' };
function formFor(recipient: Recipient): RecipientForm {
  return { phone: localPhone(recipient.phone_number), name: recipient.name, network: recipient.network, amount: amountInput(recipient.amount_minor) };
}

export function ComposeScreen({ demo, recipients, setRecipients, onReview, onFund, initialEdit }: {
  demo: WalletState; recipients: Recipient[]; setRecipients: (value: Recipient[]) => void;
  onReview: () => void; onFund: () => void; initialEdit?: number;
}) {
  const { colors } = useTheme();
  const { desktop } = useLayout();
  const visible = usePrivateViewVisible();
  const first = initialEdit === undefined ? undefined : recipients[initialEdit];
  const [editing, setEditing] = useState<number | null>(first ? initialEdit! : null);
  const [form, setForm] = useState<RecipientForm>(first ? formFor(first) : emptyForm);
  const [editor, setEditor] = useState(Boolean(first));
  const [multiple, setMultiple] = useState(true);
  const [uniform, setUniform] = useState(recipients.every((recipient) => recipient.amount_minor === recipients[0]?.amount_minor));
  const [commonAmount, setCommonAmount] = useState(recipients[0] ? amountInput(recipients[0].amount_minor) : '500');
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [contactOptions, setContactOptions] = useState<{ name: string; numbers: string[] } | null>(null);
  const [picking, setPicking] = useState(false);
  const snapshot = demo.snapshot!;
  const config = snapshot.config;
  const networks = availableNetworks(config);
  const unavailable = recipients.find((recipient) => !networks.includes(recipient.network));
  const savedTotal = total(recipients);
  const commonMinor = parseAmount(commonAmount);
  const validCommon = commonMinor !== null && commonMinor >= config.min_amount_minor && commonMinor <= config.max_amount_minor;
  const prospectiveTotal = editor ? savedTotal - (editing === null ? 0 : recipients[editing]?.amount_minor ?? 0) + (parseAmount(form.amount) ?? 0)
    : uniform ? (commonMinor ?? 0) * recipients.length : savedTotal;
  const shortfall = Math.max(0, prospectiveTotal - snapshot.wallet.available_minor);
  const atLimit = recipients.length >= (multiple ? config.max_recipients : 1);

  function update<K extends keyof RecipientForm>(key: K, value: RecipientForm[K]) {
    setForm((current) => ({ ...current, [key]: value })); setError(null);
  }
  function close() { setEditor(false); setForm(emptyForm); setEditing(null); setError(null); }
  function open() { setEditing(null); setForm({ ...emptyForm, amount: uniform ? commonAmount : '' }); setError(null); setMessage(null); setEditor(true); }
  // Validate one editor entry before inserting it into the draft or replacing the recipient being edited.
  function add() {
    try {
      const others = recipients.filter((_, index) => index !== editing);
      const recipient = validateRecipient(form, others, config);
      const next = editing === null ? [...recipients, recipient] : recipients.map((current, index) => index === editing ? recipient : current);
      const same = next.every((item) => item.amount_minor === next[0]!.amount_minor);
      setRecipients(next); setUniform(same);
      if (same) setCommonAmount(amountInput(next[0]!.amount_minor));
      close();
    } catch (problem) { setError(messageFor(problem)); }
  }
  function edit(index: number) { setEditing(index); setForm(formFor(recipients[index]!)); setError(null); setMessage(null); setEditor(true); }
  // Applying one amount across recipients updates their stored kobo values together.
  function setAmount(value: string) {
    setCommonAmount(value); setUniform(true);
    const amount = parseAmount(value);
    if (amount !== null && amount >= config.min_amount_minor && amount <= config.max_amount_minor) {
      setRecipients(recipients.map((recipient) => ({ ...recipient, amount_minor: amount })));
    }
  }
  function chooseRecent(recipient: RecentRecipient) {
    setEditing(null); setForm({ phone: localPhone(recipient.phone_number), name: recipient.name,
      network: networks.includes(recipient.network) ? recipient.network : '', amount: '' });
    setError(null); setMessage(null); setEditor(true);
  }
  function chooseContact(name: string, number: string) {
    setEditing(null); setForm({ name, phone: localPhone(number), network: '', amount: uniform ? commonAmount : '' });
    setContactOptions(null); setError(null); setEditor(true);
  }
  // Request contact access at the point of use and let the user review the chosen number before adding it.
  async function pickContact() {
    setMessage(null);
    if (Platform.OS === 'web') { setMessage(s.compose.webContacts); return; }
    setPicking(true);
    try {
      const permission = await Contacts.requestPermissionsAsync();
      if (!permission.granted) { setMessage(s.compose.deniedContacts); return; }
      const contact = await Contacts.Contact.presentPicker();
      if (!contact) return;
      const [name, phones] = await Promise.all([contact.getFullName(), contact.getPhones()]);
      const numbers = [...new Set(phones.map((phone) => normalizePhone(phone.number ?? '')).filter((phone): phone is string => phone !== null))];
      if (!numbers.length) setMessage(s.compose.noNumber);
      else if (numbers.length === 1) chooseContact(name, numbers[0]!);
      else setContactOptions({ name, numbers });
    } catch { setMessage(s.compose.contactError); }
    finally { setPicking(false); }
  }

  const affordability = shortfall > 0 && <Notice tone="error">{s.compose.shortfall(money(prospectiveTotal), money(snapshot.wallet.available_minor), money(shortfall))}</Notice>;
  const summary = <>
      <View style={[local.summary, { backgroundColor: brand.navy, borderColor: '#365F7F' }]}>
        <Copy style={[styles.small, { color: brand.onNavyMuted }]}>{s.compose.selected(recipients.length)}</Copy>
        <Copy style={{ color: brand.ice, fontWeight: '700', fontSize: 20, lineHeight: 25, letterSpacing: -0.6 }}>{s.compose.total(money(savedTotal))}</Copy>
      </View>
      <Button label={s.compose.review} onPress={onReview}
        disabled={!demo.canSubmit || !!unavailable || !recipients.length || editor || (uniform && !validCommon) || savedTotal > snapshot.wallet.available_minor} />
  </>;
  return <>
    <Page footer={desktop ? undefined : summary}>
      <Columns testID="recharge-columns" secondary={
        <View style={[{ gap: 20 }, desktop && { padding: 24, borderRadius: 20, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.surface }]}>
      {uniform ? <View style={{ gap: 12 }}>
        <Field label={s.compose.perNumber} placeholder={s.compose.amountPlaceholder} value={commonAmount} keyboardType="decimal-pad"
          onChangeText={setAmount} maxLength={12} leadingIcon="cash-outline" style={{ fontSize: 22, fontWeight: '600' }} />
        <View style={{ flexDirection: 'row', gap: 7 }}>
          {[500, 1000, 2000, 5000].filter((amount) => amount * 100 >= config.min_amount_minor && amount * 100 <= config.max_amount_minor).map((amount) => <Pressable key={amount}
            accessibilityRole="button" accessibilityLabel={`₦${amount.toLocaleString(s.locale)}`} accessibilityState={{ selected: commonMinor === amount * 100 }}
            onPress={() => setAmount(String(amount))} style={[local.preset, { backgroundColor: commonMinor === amount * 100 ? colors.primary : colors.surface, borderColor: colors.border }]}>
            <Copy style={{ fontSize: 11, fontWeight: '600', color: commonMinor === amount * 100 ? colors.onPrimary : colors.text }}>₦{amount.toLocaleString(s.locale)}</Copy>
          </Pressable>)}
        </View>
        {!validCommon && <Notice tone="warning">{s.validation.amount(money(config.min_amount_minor), money(config.max_amount_minor))}</Notice>}
      </View> : <Card style={{ gap: 7 }}>
        <Copy style={{ fontWeight: '600' }}>{s.compose.custom}</Copy>
        <Button label={s.compose.same} variant="quiet" compact onPress={() => setAmount(commonAmount || '500')} />
      </Card>}
      {!editor && affordability}
      {!editor && shortfall > 0 && config.funding_available && <Button label={s.home.fund} onPress={onFund} variant="secondary" />}
      <Copy muted style={[styles.small, { textAlign: 'center' }]}>{s.compose.available(money(snapshot.wallet.available_minor))}</Copy>
          {desktop && summary}
        </View>
      }>

      {!networks.length ? <Notice tone="warning">{s.review.providerUnavailable}</Notice>
        : unavailable && <Notice tone="warning">{s.compose.changeNetwork(unavailable.name, unavailable.network)}</Notice>}
      <View accessibilityRole="tablist" accessibilityLabel={s.compose.mode}
        style={[local.segment, { borderColor: colors.border, backgroundColor: colors.elevated }]}>
        {[false, true].map((value) => <Pressable key={String(value)} accessibilityRole="tab" accessibilityLabel={value ? s.compose.multiple : s.compose.single}
          accessibilityState={{ selected: multiple === value }} aria-selected={multiple === value}
          onPress={() => { if (!value && recipients.length > 1) setMessage(s.compose.oneOnly); else { setMultiple(value); setMessage(null); } }}
          style={[local.segmentOption, { backgroundColor: multiple === value ? colors.primary : 'transparent' }]}>
          <Copy style={{ fontWeight: '600', color: multiple === value ? colors.onPrimary : colors.text }}>{value ? s.compose.multiple : s.compose.single}</Copy>
        </Pressable>)}
      </View>
      <View style={{ gap: 10 }}>
        <View style={[styles.row, { gap: 0, flexWrap: 'wrap' }]}>
          <Copy accessibilityRole="header" style={{ fontWeight: '700', fontSize: 14 }}>{s.compose.recipients}</Copy>
          <Button label={s.compose.contacts} variant="quiet" compact onPress={() => { void pickContact(); }} loading={picking} disabled={atLimit || !networks.length} />
        </View>
        {message && <Notice>{message}</Notice>}
        {contactOptions && <Card>
          <Copy>{s.compose.chooseNumber(contactOptions.name)}</Copy>
          {contactOptions.numbers.map((number) => <Button key={number} variant="secondary" label={localPhone(number)} onPress={() => chooseContact(contactOptions.name, number)} />)}
        </Card>}
        {recipients.length > 0 ? <Card style={{ paddingVertical: 0, paddingHorizontal: 12, gap: 0 }}>
          {recipients.map((recipient, index) => <View key={recipient.phone_number} style={[local.recipient, { borderTopWidth: index ? StyleSheet.hairlineWidth : 0, borderColor: colors.border }]}>
            <Pressable accessibilityRole="button" accessibilityLabel={s.compose.remove(recipient.name)}
              onPress={() => setRecipients(recipients.filter((_, itemIndex) => itemIndex !== index))} style={styles.iconButton}>
              <View style={{ backgroundColor: colors.primary, width: 21, height: 21, borderRadius: 6, alignItems: 'center', justifyContent: 'center' }}>
                <Icon name="remove" color={colors.onPrimary} size={16} />
              </View>
            </Pressable>
            <View style={{ flex: 1, gap: 2 }}>
              <Copy style={{ fontSize: 13, fontWeight: '500' }}>{localPhone(recipient.phone_number)}</Copy>
              <Copy muted style={{ fontSize: 11 }} numberOfLines={1}>{recipient.name}</Copy>
            </View>
            <View style={{ alignItems: 'flex-end', gap: 2 }}><NetworkLabel network={recipient.network} />
              {!uniform && <Copy style={{ fontSize: 11, fontWeight: '600' }}>{money(recipient.amount_minor)}</Copy>}
            </View>
            <IconButton label={s.compose.edit(recipient.name)} name="create-outline" onPress={() => edit(index)} />
          </View>)}
        </Card> : <Card style={{ alignItems: 'center', gap: 8, paddingVertical: 24 }}>
          <Icon name="people-outline" size={31} color={colors.primary} />
          <Copy style={{ fontWeight: '600' }}>{s.compose.empty}</Copy>
          <Copy muted style={{ textAlign: 'center', fontSize: 12, maxWidth: 230 }}>{s.compose.emptyHint}</Copy>
        </Card>}
        <Button label={s.compose.add} icon="add" variant="secondary" onPress={open} disabled={atLimit || !networks.length} />
      </View>
      {snapshot.recent.length > 0 && <View style={{ gap: 8 }}>
        <Copy muted style={styles.label}>{s.compose.recent}</Copy>
        <View style={styles.wrap}>{snapshot.recent.map((recipient) => <Chip key={recipient.phone_number}
          label={`${recipient.name} · ${localPhone(recipient.phone_number).slice(-4)}`} accessibilityLabel={s.compose.recentAction(recipient.name)}
          disabled={atLimit || !networks.length || recipients.some((item) => item.phone_number === recipient.phone_number)} onPress={() => chooseRecent(recipient)} />)}</View>
      </View>}
      </Columns>
    </Page>
    <Modal visible={editor && visible} transparent animationType="slide" onRequestClose={close}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={[local.scrim, desktop && { justifyContent: 'center', padding: 28 }]}>
        <View accessibilityViewIsModal style={[local.sheet, { backgroundColor: colors.surface }, desktop && { borderRadius: 24, maxWidth: 530 }]}>
          <View style={[styles.row, { paddingHorizontal: 22, paddingTop: 13 }]}>
            <Copy accessibilityRole="header" style={{ fontSize: 20, fontWeight: '700' }}>{editing === null ? s.compose.addTitle : s.compose.editTitle}</Copy>
            <IconButton label={s.common.close} name="close" onPress={close} />
          </View>
          <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ padding: 22, paddingTop: 8, gap: 16 }}>
            <Field label={s.compose.phone} placeholder={s.compose.phonePlaceholder} keyboardType="phone-pad" leadingIcon="phone-portrait-outline"
              autoComplete="off" maxLength={30} value={form.phone} onChangeText={(value) => update('phone', value)} />
            <Field label={s.compose.name} placeholder={s.compose.namePlaceholder} autoCapitalize="words" maxLength={80}
              value={form.name} onChangeText={(value) => update('name', value)} />
            <View style={{ gap: 8 }}><Copy style={styles.label}>{s.compose.network}</Copy>
              <View style={styles.wrap}>{networks.map((network) => <Chip key={network} label={network}
                selected={form.network === network} onPress={() => update('network', network)} />)}</View>
              <Copy muted style={styles.small}>{networks.length ? s.compose.networkHint : s.review.providerUnavailable}</Copy>
            </View>
            <Field label={s.compose.amount} placeholder="0.00" keyboardType="decimal-pad" maxLength={12}
              value={form.amount} onChangeText={(value) => update('amount', value)} />
            <View style={styles.wrap}>{[100, 200, 500, 1000].filter((amount) => amount * 100 >= config.min_amount_minor && amount * 100 <= config.max_amount_minor).map((amount) => <Chip key={amount} label={`₦${amount.toLocaleString(s.locale)}`}
              selected={parseAmount(form.amount) === amount * 100} onPress={() => update('amount', String(amount))} />)}</View>
            {error && <Notice tone="error">{error}</Notice>}
            {affordability}
            <Button label={editing === null ? s.compose.addToBatch : s.compose.save} onPress={add} disabled={editing === null && atLimit} />
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  </>;
}

const local = StyleSheet.create({
  segment: { flexDirection: 'row', borderRadius: 18, borderWidth: 1, padding: 3 },
  segmentOption: { flex: 1, minHeight: 47, borderRadius: 15, alignItems: 'center', justifyContent: 'center' },
  recipient: { flexDirection: 'row', gap: 4, alignItems: 'center', paddingVertical: 10 },
  preset: { flex: 1, minHeight: 44, borderWidth: 1, borderRadius: 12, alignItems: 'center', justifyContent: 'center' },
  summary: { borderWidth: 1, borderRadius: 15, paddingHorizontal: 16, paddingVertical: 13, gap: 8, flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between' },
  scrim: { flex: 1, backgroundColor: '#071A27AA', justifyContent: 'flex-end', alignItems: 'center' },
  sheet: { width: '100%', maxWidth: 470, maxHeight: '94%', borderTopLeftRadius: 26, borderTopRightRadius: 26, paddingBottom: 14 },
});
