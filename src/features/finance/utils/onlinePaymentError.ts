/** Le paiement en ligne précédent est sans confirmation : la famille ne doit pas repayer (#676). */
export function isPaymentToVerify(error: unknown): boolean {
    const headers = (error as { response?: { headers?: Record<string, unknown> } })?.response?.headers;
    const state = headers?.["x-payment-initiation-status"];
    return state === "TO_VERIFY" || state === "UNCERTAIN";
}
