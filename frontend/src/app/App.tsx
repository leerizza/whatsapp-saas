import { Navigate, Outlet, Route, Routes } from 'react-router';
import {
  ForgotPasswordPage,
  LoginPage,
  RegisterPage,
  ResetPasswordPage,
} from '../features/auth/pages';
import { AnalyticsPage } from '../features/analytics/AnalyticsPage';
import { OverviewPage } from '../features/analytics/OverviewPage';
import { CampaignPage } from '../features/campaigns/CampaignPage';
import { CampaignsPage } from '../features/campaigns/CampaignsPage';
import { CampaignWizard } from '../features/campaigns/CampaignWizard';
import { ContactsPage } from '../features/contacts/ContactsPage';
import { ImportPage } from '../features/contacts/ImportPage';
import { IntegrationsPage } from '../features/integrations/IntegrationsPage';
import { TemplatesPage } from '../features/templates/TemplatesPage';
import { MembersPage } from '../features/workspaces/MembersPage';
import { SettingsPage } from '../features/workspaces/SettingsPage';
import { WorkspacesPage } from '../features/workspaces/WorkspacesPage';
import { AppLayout } from '../layouts/AppLayout';
import { useSession } from '../lib/session';
import { Loading } from '../components/states';

const Waiting = () => (
  <div className="p-4">
    <Loading />
  </div>
);

/** Convenience only. The API enforces access on every request. */
function SignedIn() {
  const session = useSession();
  if (session === undefined) return <Waiting />;
  return session ? <AppLayout /> : <Navigate to="/login" replace />;
}

function SignedOut() {
  const session = useSession();
  if (session === undefined) return <Waiting />;
  return session ? <Navigate to="/workspaces" replace /> : <Outlet />;
}

export function App() {
  return (
    <Routes>
      <Route element={<SignedOut />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      </Route>
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route element={<SignedIn />}>
        <Route path="/workspaces" element={<WorkspacesPage />} />
        <Route path="/contacts" element={<ContactsPage />} />
        <Route path="/contacts/import" element={<ImportPage />} />
        <Route path="/templates" element={<TemplatesPage />} />
        <Route path="/overview" element={<OverviewPage />} />
        <Route path="/analytics" element={<AnalyticsPage />} />
        <Route path="/campaigns" element={<CampaignsPage />} />
        <Route path="/campaigns/new" element={<CampaignWizard />} />
        <Route path="/campaigns/:id" element={<CampaignPage />} />
        <Route path="/campaigns/:id/edit/:step" element={<CampaignWizard />} />
        <Route path="/integrations" element={<IntegrationsPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/settings/members" element={<MembersPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/workspaces" replace />} />
    </Routes>
  );
}
