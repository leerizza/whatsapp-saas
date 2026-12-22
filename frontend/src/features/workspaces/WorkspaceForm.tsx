import { Button, Field, Select, Status } from '../../components/ui';
import type { Schemas } from '../../lib/api';
import { text } from '../auth/useSubmit';
import { TIMEZONES } from './queries';

type Input = Schemas['WorkspaceInput'];

export function WorkspaceForm({
  initial,
  submitLabel,
  busy,
  error,
  success,
  onSubmit,
}: {
  initial?: Input;
  submitLabel: string;
  busy: boolean;
  error: string | undefined;
  success?: string | undefined;
  onSubmit: (input: Input) => void;
}) {
  const zones = TIMEZONES.some(([zone]) => zone === initial?.timezone)
    ? TIMEZONES
    : [...TIMEZONES, ...(initial ? [[initial.timezone, initial.timezone] as const] : [])];
  return (
    <form
      className="max-w-[30rem] space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        onSubmit({
          name: text(form, 'name'),
          category: text(form, 'category'),
          timezone: text(form, 'timezone'),
        });
      }}
    >
      <Field
        label="Nama workspace"
        name="name"
        maxLength={120}
        defaultValue={initial?.name}
        required
      />
      <Field
        label="Kategori usaha"
        name="category"
        maxLength={80}
        hint="Contoh: jasa kebersihan, ritel, pendidikan."
        defaultValue={initial?.category}
        required
      />
      <Select
        label="Zona waktu"
        name="timezone"
        options={zones}
        defaultValue={initial?.timezone ?? 'Asia/Jakarta'}
      />
      <Status error={error} success={success} />
      <Button type="submit" disabled={busy}>
        {busy ? 'Menyimpan…' : submitLabel}
      </Button>
    </form>
  );
}
