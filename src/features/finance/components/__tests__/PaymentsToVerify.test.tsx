import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { apiClient } from '@/api/client';
import { initiationState, isPaymentToVerify } from '../../utils/onlinePaymentError';
import { PaymentsToVerify } from '../PaymentsToVerify';

vi.mock('@/api/client', () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));
vi.mock('@/contexts/TenantContext', () => ({ useTenant: () => ({ tenant: { id: 't1' } }) }));
const auth = { roles: ['ACCOUNTANT'] };
vi.mock('@/contexts/AuthContext', () => ({ useAuth: () => auth }));
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: 'fr' } }),
}));

const item = {
  id: 'i1', invoice_number: 'FAC-1', student_name: 'Élève Fictif', provider: 'paytech',
  reference: 'PT-0123456789ABCDEF', amount: 150000, currency: 'GNF', created_at: '2026-12-30T08:00:00Z', collected: false,
};

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><PaymentsToVerify /></QueryClientProvider>);
}

describe('PaymentsToVerify', () => {
  beforeEach(() => { vi.resetAllMocks(); auth.roles = ['ACCOUNTANT']; });

  it('ne demande rien au serveur pour un compte qui ne peut pas décider', () => {
    auth.roles = ['DIRECTOR'];
    const { container } = renderPanel();
    expect(container).toBeEmptyDOMElement();
    expect(apiClient.get).not.toHaveBeenCalled();
  });

  it('exige un motif avant de débloquer', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ data: { total: 1, items: [item] } });
    vi.mocked(apiClient.post).mockResolvedValue({ data: { released: true } });
    renderPanel();
    await userEvent.click(await screen.findByRole('button', { name: 'finances.toVerify.release' }));
    const confirm = screen.getByRole('button', { name: 'finances.toVerify.confirm' });
    expect(confirm).toBeDisabled();
    await userEvent.type(screen.getByLabelText('finances.toVerify.reason'), '  aucun débit ');
    await userEvent.click(confirm);
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith(
      '/payments/initiations/i1/release/', { reason: 'aucun débit' }));
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
  });

  it('signale une panne de lecture, sans rien afficher à un compte non autorisé', async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce({ response: { status: 500 } });
    const { unmount } = renderPanel();
    expect(await screen.findByRole('alert')).toHaveTextContent('finances.toVerify.loadError');
    unmount();
    vi.mocked(apiClient.get).mockRejectedValueOnce({ response: { status: 403 } });
    const { container } = renderPanel();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledTimes(2));
    expect(container).toBeEmptyDOMElement();
  });

  it('avertit quand l’opérateur a déjà encaissé', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ data: { total: 1, items: [{ ...item, collected: true }] } });
    renderPanel();
    expect(await screen.findByText('finances.toVerify.collected')).toBeInTheDocument();
  });

  it('reconnaît les états où la famille ne doit pas repayer', () => {
    const error = (state: string) => ({ response: { headers: { 'x-payment-initiation-status': state } } });
    expect(isPaymentToVerify(error('TO_VERIFY'))).toBe(true);
    expect(isPaymentToVerify(error('UNCERTAIN'))).toBe(true);
    expect(isPaymentToVerify(error('INITIATED'))).toBe(false);
    expect(initiationState(error('CONFIRMED'))).toBe('CONFIRMED');
    expect(isPaymentToVerify(new Error('réseau'))).toBe(false);
  });
});
