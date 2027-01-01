import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { apiClient } from '@/api/client';
import { AccountingExportDialog } from '../AccountingExportDialog';

vi.mock('@/api/client', () => ({ apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }));
vi.mock('@/contexts/TenantContext', () => ({ useTenant: () => ({ tenant: { id: 't1' } }) }));
const auth = { roles: ['ACCOUNTANT'] };
vi.mock('@/contexts/AuthContext', () => ({ useAuth: () => auth }));
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key.replace('finances.export.', ''), i18n: { language: 'fr' } }),
}));

const settings = { start_date: '2027-01-01', journal: 'GSP', credit_account: '411900', accounts: { CASH: '571000' } };
// Au-delà de 2^53 : un nombre JavaScript perdrait un franc.
const groups = [
  { day: '2027-01-15', kind: 'RECORDED', method: 'CASH', count: 2, amount: '9007199254740993' },
  { day: '2027-01-15', kind: 'REVERSED', method: 'CASH', count: 1, amount: '1' },
];
const state = { enabled: true, settings, pending: groups, excluded: [], excluded_count: 0, mismatches: 0 };
const batch = {
  id: 'b1', number: 'GSP-20270115-1', day: '2027-01-15', status: 'PREPARED', groups, created_by: 'Compte Fictif',
  decided_by: null, first_downloaded_at: null, can_approve: true,
};
const serve = (current: object, items: object[] = []) => vi.mocked(apiClient.get).mockImplementation(
  async (url: string) => ({ data: url.endsWith('batches/') ? { items, total: items.length } : current }) as never);

function renderDialog() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><AccountingExportDialog /></QueryClientProvider>);
}
const open = async () => userEvent.click(await screen.findByRole('button', { name: 'title' }));

describe('AccountingExportDialog', () => {
  beforeEach(() => { vi.resetAllMocks(); auth.roles = ['ACCOUNTANT']; });

  it('reste invisible quand la fonction est éteinte', async () => {
    serve({ enabled: false });
    const { container } = renderDialog();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('ne demande rien au serveur pour la direction, qui consulte seulement', () => {
    auth.roles = ['DIRECTOR'];
    const { container } = renderDialog();
    expect(container).toBeEmptyDOMElement();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it('affiche un total exact et prépare un lot', async () => {
    serve(state);
    vi.mocked(apiClient.post).mockResolvedValue({ data: batch });
    renderDialog();
    await open();
    const section = screen.getByRole('region', { name: 'pending' });
    expect(section.textContent?.replace(/\s/g, '')).toContain('net9007199254740992GNF');
    await userEvent.click(within(section).getByRole('button', { name: 'prepare' }));
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith(
      '/payments/accounting-export/batches/', { day: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/) }));
  });

  it("empêche l'auteur d'approuver son lot et explique pourquoi", async () => {
    serve(state, [{ ...batch, can_approve: false }]);
    renderDialog();
    await open();
    expect(await screen.findByRole('button', { name: 'approve' })).toBeDisabled();
    expect(screen.getByText('needsOther')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'download' })).not.toBeInTheDocument();
  });

  it('approuve le lot préparé par une autre personne', async () => {
    serve(state, [batch]);
    vi.mocked(apiClient.post).mockResolvedValue({ data: { ...batch, status: 'APPROVED' } });
    renderDialog();
    await open();
    await userEvent.click(await screen.findByRole('button', { name: 'approve' }));
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith('/payments/accounting-export/batches/b1/approve/'));
  });

  it('montre les paiements écartés et les anomalies', async () => {
    serve({ ...state, pending: [], mismatches: 2, excluded_count: 1,
      excluded: [{ payment_id: 'p1', reference: 'REC-1', day: '2027-01-15', amount: '10.50', currency: 'GNF', reason: 'FRACTIONAL' }] });
    renderDialog();
    await open();
    expect(screen.getByRole('alert')).toHaveTextContent('mismatches');
    expect(screen.getByText(/reasons\.FRACTIONAL/)).toHaveTextContent('REC-1');
    expect(screen.getByRole('button', { name: 'prepare' })).toBeDisabled();
  });

  it('commence par les réglages et n’envoie pas les comptes vides', async () => {
    serve({ ...state, settings: null, pending: [] });
    vi.mocked(apiClient.put).mockResolvedValue({ data: {} });
    renderDialog();
    await open();
    expect(screen.queryByRole('region', { name: 'pending' })).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('journal'), 'GSP');
    await userEvent.type(screen.getByLabelText('credit'), '411900');
    await userEvent.type(screen.getByLabelText('methods.CASH'), '571000');
    await userEvent.click(screen.getByRole('button', { name: 'save' }));
    await waitFor(() => expect(apiClient.put).toHaveBeenCalledWith('/payments/accounting-export/settings/',
      expect.objectContaining({ journal: 'GSP', credit_account: '411900', accounts: { CASH: '571000' } })));
  });
});
