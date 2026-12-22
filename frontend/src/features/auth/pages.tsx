import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { Button, Field, Status } from '../../components/ui';
import { AuthLayout } from '../../layouts/AuthLayout';
import { useSession } from '../../lib/session';
import { auth } from '../../lib/supabase';
import { text, useSubmit } from './useSubmit';
import { Loading } from '../../components/states';

const MIN_PASSWORD = 10;
const LINK = 'text-accent underline';

function NewPassword() {
  return (
    <Field
      label="Kata sandi baru"
      name="password"
      type="password"
      autoComplete="new-password"
      minLength={MIN_PASSWORD}
      hint={`Minimal ${MIN_PASSWORD} karakter.`}
      required
    />
  );
}

function Email() {
  return <Field label="Email" name="email" type="email" autoComplete="email" required />;
}

export function LoginPage() {
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const { error: failure } = await auth.signInWithPassword({
      email: text(form, 'email'),
      password: text(form, 'password'),
    });
    // One message for every cause, so it does not reveal which emails are registered.
    return failure ? 'Email atau kata sandi salah, atau email belum dikonfirmasi.' : undefined;
  });
  return (
    <AuthLayout title="Masuk">
      <form onSubmit={onSubmit} className="space-y-4">
        <Email />
        <Field
          label="Kata sandi"
          name="password"
          type="password"
          autoComplete="current-password"
          required
        />
        <Status error={error} />
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? 'Memproses…' : 'Masuk'}
        </Button>
      </form>
      <p>
        <Link className={LINK} to="/forgot-password">
          Lupa kata sandi?
        </Link>
      </p>
      <p>
        Belum punya akun?{' '}
        <Link className={LINK} to="/register">
          Daftar
        </Link>
      </p>
    </AuthLayout>
  );
}

export function RegisterPage() {
  const [sent, setSent] = useState(false);
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const { error: failure } = await auth.signUp({
      email: text(form, 'email'),
      password: text(form, 'password'),
      options: { emailRedirectTo: `${window.location.origin}/login` },
    });
    if (failure?.code === 'weak_password') return 'Kata sandi terlalu lemah.';
    if (failure && failure.code !== 'user_already_exists') {
      return 'Pendaftaran belum berhasil. Coba lagi nanti.';
    }
    setSent(true);
    return undefined;
  });
  return (
    <AuthLayout title="Daftar">
      {sent ? (
        <p role="status">
          Jika email dapat didaftarkan, kami telah mengirim tautan konfirmasi. Buka tautan itu untuk
          melanjutkan.
        </p>
      ) : (
        <form onSubmit={onSubmit} className="space-y-4">
          <Email />
          <NewPassword />
          <Status error={error} />
          <Button type="submit" disabled={busy} className="w-full">
            {busy ? 'Memproses…' : 'Daftar'}
          </Button>
        </form>
      )}
      <p>
        <Link className={LINK} to="/login">
          Kembali ke halaman masuk
        </Link>
      </p>
    </AuthLayout>
  );
}

export function ForgotPasswordPage() {
  const [sent, setSent] = useState(false);
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    await auth.resetPasswordForEmail(text(form, 'email'), {
      redirectTo: `${window.location.origin}/reset-password`,
    });
    setSent(true);
    return undefined;
  });
  return (
    <AuthLayout title="Lupa kata sandi">
      {sent ? (
        <p role="status">Jika email terdaftar, kami telah mengirim tautan untuk mengganti sandi.</p>
      ) : (
        <form onSubmit={onSubmit} className="space-y-4">
          <Email />
          <Status error={error} />
          <Button type="submit" disabled={busy} className="w-full">
            {busy ? 'Memproses…' : 'Kirim tautan'}
          </Button>
        </form>
      )}
      <p>
        <Link className={LINK} to="/login">
          Kembali ke halaman masuk
        </Link>
      </p>
    </AuthLayout>
  );
}

export function ResetPasswordPage() {
  const session = useSession();
  const navigate = useNavigate();
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const { error: failure } = await auth.updateUser({ password: text(form, 'password') });
    if (failure?.code === 'same_password') return 'Gunakan kata sandi yang berbeda.';
    if (failure) return 'Kata sandi belum dapat diganti. Minta tautan baru.';
    await navigate('/workspaces');
    return undefined;
  });
  return (
    <AuthLayout title="Ganti kata sandi">
      {session === undefined && <Loading />}
      {session === null && (
        <p role="alert">
          Tautan tidak berlaku atau sudah kedaluwarsa.{' '}
          <Link className={LINK} to="/forgot-password">
            Minta tautan baru
          </Link>
        </p>
      )}
      {session && (
        <form onSubmit={onSubmit} className="space-y-4">
          <NewPassword />
          <Status error={error} />
          <Button type="submit" disabled={busy} className="w-full">
            {busy ? 'Memproses…' : 'Simpan'}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
