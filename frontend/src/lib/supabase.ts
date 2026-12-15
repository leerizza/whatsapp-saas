import { createClient } from '@supabase/supabase-js';
import { env } from './env';

/** Used only for sign-in. All business data goes through the API. */
export const auth = createClient(env.supabaseUrl, env.supabaseKey, {
  auth: { flowType: 'pkce' },
}).auth;
