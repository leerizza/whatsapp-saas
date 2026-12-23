import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Card, Field, Status, Button } from '../../components/ui';
import { Loading } from '../../components/states';
import { api, messageOf, unwrap } from '../../lib/api';
import { text, useSubmit } from '../auth/useSubmit';
import { withKey } from '../contacts/queries';
import { formatMoney, usageQuery } from './queries';

/**
 * The monthly limit, frequency cap and quiet hours (D27, D28). Everyone who runs campaigns
 * reads them; only the owner changes them, and the API checks that again.
 */
export function UsageLimits({ workspaceId, owner }: { workspaceId: string; owner: boolean }) {
  const queryClient = useQueryClient();
  const usage = useQuery(usageQuery(workspaceId));
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const rupiah = Number(text(form, 'limit'));
    const cap = Number(text(form, 'cap'));
    if (!Number.isInteger(rupiah) || rupiah < 0) return 'Isi batas dalam Rupiah, tanpa desimal.';
    const saved = unwrap(
      await api.PUT('/api/v1/usage/limits', {
        params: { header: withKey(workspaceId) },
        body: {
          limit_minor: rupiah * 100,
          currency: 'IDR',
          frequency_cap: cap,
          quiet_hours: { start: text(form, 'quiet-start'), end: text(form, 'quiet-end') },
        },
      }),
    );
    queryClient.setQueryData(usageQuery(workspaceId).queryKey, saved);
    return undefined;
  });
  if (usage.isPending) return <Loading />;
  if (usage.isError)
    return (
      <Card title="Batas penggunaan">
        <Status error={messageOf(usage.error)} />
      </Card>
    );
  const current = usage.data;
  const quiet = current.quiet_hours ?? { start: '21:00', end: '08:00' };
  return (
    <Card title="Batas penggunaan">
      <p>
        Bulan ini: {formatMoney(current.reserved_minor, current.currency)} dipesan dari{' '}
        {current.configured
          ? formatMoney(current.limit_minor, current.currency)
          : 'batas yang belum diatur'}
        . Estimasi biaya; tagihan aktual dapat berbeda.
      </p>
      {!current.configured && (
        <p role="status" className="text-danger">
          Kampanye belum dapat dikirim sampai pemilik mengatur batas bulan ini.
        </p>
      )}
      {owner ? (
        <form onSubmit={(event) => void onSubmit(event)} className="space-y-4">
          <Field
            label="Batas bulanan (Rupiah)"
            name="limit"
            type="number"
            min={0}
            step="1"
            required
            defaultValue={current.configured ? current.limit_minor / 100 : ''}
            hint="Pengiriman berhenti bila batas ini tercapai."
          />
          <Field
            label="Batas frekuensi (pesan kampanye per kontak per 24 jam)"
            name="cap"
            type="number"
            min={1}
            max={100}
            required
            defaultValue={current.frequency_cap}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="Jam tenang mulai"
              name="quiet-start"
              type="time"
              required
              defaultValue={quiet.start}
            />
            <Field
              label="Jam tenang selesai"
              name="quiet-end"
              type="time"
              required
              defaultValue={quiet.end}
              hint="Pesan di jam tenang ditunda, tidak dilewati. Waktu mulai dan selesai yang sama berarti tanpa jam tenang."
            />
          </div>
          <Status error={error} />
          <Button type="submit" disabled={busy}>
            {busy ? 'Menyimpan…' : 'Simpan batas'}
          </Button>
        </form>
      ) : (
        <dl className="grid gap-2 sm:grid-cols-2">
          <div>
            <dt className="text-muted">Batas frekuensi</dt>
            <dd>{current.frequency_cap} pesan kampanye per kontak per 24 jam</dd>
          </div>
          <div>
            <dt className="text-muted">Jam tenang</dt>
            <dd>
              {quiet.start}–{quiet.end}
            </dd>
          </div>
        </dl>
      )}
    </Card>
  );
}
