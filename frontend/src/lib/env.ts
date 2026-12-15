function required(name: keyof ImportMetaEnv & string): string {
  const value: unknown = import.meta.env[name];
  if (typeof value !== 'string' || value === '') {
    throw new Error(`${name} is not configured. See docs/ENVIRONMENT_SETUP.md.`);
  }
  return value;
}

export const env = {
  apiBaseUrl: required('VITE_API_BASE_URL'),
  supabaseUrl: required('VITE_SUPABASE_URL'),
  supabaseKey: required('VITE_SUPABASE_PUBLISHABLE_KEY'),
};
