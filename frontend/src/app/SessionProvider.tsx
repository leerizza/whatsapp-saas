import type { Session } from '@supabase/supabase-js';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { SessionContext } from '../lib/session';
import { auth } from '../lib/supabase';

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>();
  const queryClient = useQueryClient();
  const userId = useRef<string>(undefined);

  useEffect(() => {
    const { data } = auth.onAuthStateChange((_, next) => {
      // Cached data must never be shown to a different user.
      if (userId.current !== next?.user.id) queryClient.clear();
      userId.current = next?.user.id;
      setSession(next);
    });
    return () => {
      data.subscription.unsubscribe();
    };
  }, [queryClient]);

  return <SessionContext value={session}>{children}</SessionContext>;
}
