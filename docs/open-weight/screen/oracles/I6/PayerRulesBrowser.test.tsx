// Screen copy of the reference test (2026-11-13). Checks that rested on details the plan does
// not state were loosened or dropped; each change is marked "Screen:".
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PayerRulesBrowser } from '../PayerRulesBrowser';

const contractRule = {
  id: 'rule-contract', payer_id: 'payer-1', document_id: 'doc-1', rule_type: 'frequency_limit',
  field_name: 'cpt_codes', ai_summary: 'Three units daily', confidence_score: 0.9, created_at: '2026-10-11',
  rule_data: {
    contract_version: 1, specialty: ['unknown'], applicability_status: 'unknown', jurisdiction: 'NY',
    source_publication_date: '2026-01-01', effective_date: '2026-02-01', expiration_date: null,
    approval_method: 'human', human_verified: true, verified_by: 'reviewer@example.com',
    confidence_provenance: { type: 'self_rated' },
  },
};
const legacyRule = {
  id: 'rule-legacy', payer_id: 'payer-1', document_id: 'doc-1', rule_type: 'frequency_limit',
  field_name: 'cpt_codes', ai_summary: 'Legacy daily maximum', confidence_score: 0.85, created_at: '2026-10-11',
  rule_data: { specialty: ['physical_therapy'], effective_date: '2026-01-01' },
};

// Screen: keep the module's other exports, so a helper the change adds does not crash the mock.
vi.mock('@/hooks/usePayerRules', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  usePayersWithRules: () => ({ data: [{ id: 'payer-1', name: 'Example Payer', rules_count: 2 }], isLoading: false, isError: false }),
  usePayerRules: () => ({ data: [contractRule, legacyRule], isLoading: false }),
  useSearchPayerRules: () => ({ data: [] }),
  usePayerRuleSuggestions: () => ({ data: [] }),
}));

describe('payer rules browser contract fields', () => {
  it('shows stored scope, dates and approval without substituting defaults', () => {
    render(<PayerRulesBrowser />);
    fireEvent.click(screen.getByText('Example Payer'));

    // Screen: the plan says to show the stored values with no defaults; it gives no label
    // wording. Check the values appear, no default is substituted, and nothing says automated.
    // Case is ignored: a label such as "Human" shows the stored value.
    const page = document.body.textContent ?? '';
    for (const value of ['unknown', 'NY', '2026-01-01', '2026-02-01', 'human', 'reviewer@example.com', 'physical_therapy']) {
      expect(page.toLowerCase()).toContain(value.toLowerCase());
    }
    expect(page).not.toMatch(/all providers/i);
    expect(page).not.toMatch(/automated/i);
  });
});
