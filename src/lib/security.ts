/**
 * Security utilities for Academy Guinéenne
 * Focus on OWASP Top 10 mitigations for frontend
 */

/**
 * Sanitizes a value for CSV export to prevent Formula Injection (CSV Injection).
 * Any value starting with =, +, -, @, or tab/return is prefixed with a single quote.
 */
export const sanitizeForCSV = (value: any): string => {
    if (value === null || value === undefined) return '';
    const str = String(value);
    // Un nombre reste un nombre (montant négatif, par exemple).
    if (/^-?\d+([.,]\d+)?$/.test(str)) return str;

    // CSV-EXPORTS-01 : début de cellule, ou après un séparateur que le tableur peut interpréter
    // (« ; » en français, « , » en anglais), éventuellement suivi d'espaces ou de guillemets.
    return str.replace(/(^|[;,\t\r\n])([\s"]*)(?=[=+\-@＝＋－＠])/g, "$1$2'");
};

/** Cellule CSV prête à écrire : texte neutralisé, entre guillemets si nécessaire. */
export const csvCell = (value: unknown): string => {
    const str = sanitizeForCSV(value);
    return /[;,"\t\r\n]/.test(str) && !/^-?\d+[.,]\d+$/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
};

/**
 * Escapes HTML to prevent XSS (fallback for non-React contexts)
 */
export const escapeHTML = (str: string): string => {
    return str.replace(/[&<>"']/g, (m) => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;'
    }[m] || m));
};
