export function initiationState(error: unknown): unknown {
    return (error as { response?: { headers?: Record<string, unknown> } })
        ?.response?.headers?.["x-payment-initiation-status"];
}

/** Le paiement en ligne précédent est sans confirmation : la famille ne doit pas repayer (#676). */
export function isPaymentToVerify(error: unknown): boolean {
    const state = initiationState(error);
    return state === "TO_VERIFY" || state === "UNCERTAIN";
}
