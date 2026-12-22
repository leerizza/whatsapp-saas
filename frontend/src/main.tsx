import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router';
import { App } from './app/App';
import { SessionProvider } from './app/SessionProvider';
import '@fontsource-variable/inter';
import './index.css';
import { RequestError } from './lib/api';
import { applyTheme, currentTheme } from './lib/theme';

applyTheme(currentTheme());

const queryClient = new QueryClient({
  defaultOptions: {
    // An answer from the API is final; only connection failures are tried again.
    queries: { retry: (count, error) => !(error instanceof RequestError) && count < 2 },
  },
});

const root = document.getElementById('root');
if (!root) throw new Error('#root is missing');

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <SessionProvider>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </SessionProvider>
    </QueryClientProvider>
  </StrictMode>,
);
