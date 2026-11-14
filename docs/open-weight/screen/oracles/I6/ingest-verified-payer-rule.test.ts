// Screen copy of the reference test (2026-11-13). Checks that rested on details the plan does
// not state were loosened or dropped; each change is marked "Screen:".
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { query } from '../lib/db';
import { handler, mapVerifiedRule, parsePubSubPushMessage } from '../ingest-verified-payer-rule';

vi.mock('../lib/db', () => ({ query: vi.fn() }));

function storedRow(name: string) {
  const path = fileURLToPath(new URL(`./fixtures/payer-rule-contract/stored-row-events/${name}`, import.meta.url));
  return JSON.parse(readFileSync(path, 'utf8')).rule;
}

describe('verified payer rule mapping', () => {
  beforeEach(() => {
    vi.mocked(query).mockReset();
  });

  it('maps contract rows from executable meaning without re-checking their stored shape', () => {
    const unitLimit = mapVerifiedRule(storedRow('unit-limit.json'));
    expect(unitLimit).toMatchObject({ category: 'frequency_limits', limits: { max_units_per_day: 3 } });
    // Screen: dropped "plan_restrictions stay in conditions"; the plan says a unit limit fills only limits.

    const modifier = mapVerifiedRule(storedRow('required-modifier.json'));
    expect(modifier.category).toBe('modifier_requirements');
    expect(modifier.applicability).toMatchObject({ modifier_codes: ['GP'] });
    // Screen: dropped "modifiers is undefined"; the plan does not say absent rather than empty.

    const pair = mapVerifiedRule(storedRow('prohibited-code-pair.json'));
    expect(pair.category).toBe('code_combinations');
    expect(pair.conditions.restricted_combinations).toEqual([['98940', '97140']]);

    const advisory = mapVerifiedRule(storedRow('advisory-annual-limit.json'));
    expect(advisory.limits).toEqual({});
    // Screen: the plan says advisory rules get no restricted_combinations, not empty conditions.
    expect(advisory.conditions?.restricted_combinations ?? []).toEqual([]);
    expect(advisory.applicability).toMatchObject({ modifiers: [], modifier_codes: [] });
    expect(advisory.ruleData.conditions).toMatchObject({ plan_restrictions: ['Annual limits vary by plan'] });

    const legacy = mapVerifiedRule(storedRow('legacy-no-contract-version.json'));
    expect(legacy.category).toBe('frequency_limits');
    expect(legacy.limits).toEqual({ max_units_per_day: 4 });
    expect(legacy.ruleData.approval_method).toBeUndefined();
  });

  it('preserves contract approval, dates and confidence provenance in the stored row', () => {
    const rule = storedRow('unit-limit.json');
    const mapped = mapVerifiedRule(rule);
    expect(mapped.ruleData).toEqual(rule);
    expect(mapped.ruleData).toMatchObject({
      specialty: ['physical_therapy'],
      jurisdiction: 'NY',
      source_publication_date: '2026-01-01',
      effective_date: '2026-02-01',
      expiration_date: null,
      approval_method: 'human',
      human_verified: true,
      verified_by: 'reviewer@example.com',
      confidence_provenance: { type: 'self_rated' },
    });
  });

  it('keeps the engine contract files byte-identical to engine commit 11b063b', () => {
    // SHA-256 of claimcode-payer-rules-engine/contracts/* at the commit that defined contract v1.
    const expected: Record<string, string> = {
      'payer_rule_contract.schema.json': 'c6c4e1f922634d52bcca403fd55d3c75867ad0b9b125fadfe979a071502a5868',
      'contracts/fixtures/invalid-unit-limit.json': '86d812b9ac991aabe85b19f47dbaeaabf92edf830cde8f6ba209865362f086fc',
      'contracts/fixtures/valid-unit-limit.json': '1b5152e59d22cb8be3de38201d1bd51f10fed9c5607eb28127e3f3530220c617',
    };
    for (const [name, sha] of Object.entries(expected)) {
      const path = fileURLToPath(new URL(`./fixtures/payer-rule-contract/${name}`, import.meta.url));
      expect(createHash('sha256').update(readFileSync(path)).digest('hex'), name).toBe(sha);
    }
  });

  it('stores sent approval and confidence provenance unchanged, never upgrading them', () => {
    const rule = {
      ...storedRow('unit-limit.json'),
      approval_method: 'automated',
      human_verified: false,
      verified_by: null,
      specialty: ['unknown'],
      applicability_status: 'unknown',
      confidence_provenance: { type: 'independent_model', model_id: 'jev', model_version: '2026-10' },
    };
    const mapped = mapVerifiedRule(rule);
    expect(mapped.ruleData).toEqual(rule);
    expect(mapped.ruleData.confidence_provenance).toEqual({ type: 'independent_model', model_id: 'jev', model_version: '2026-10' });
    expect(mapped.ruleData.approval_method).toBe('automated');
    expect(mapped.ruleData.human_verified).toBe(false);
    // Screen: dropped where specialty sits beyond the stored row; the plan says "as sent", not where.
  });

  it('maps a legacy row exactly as before contract support', () => {
    const legacy = storedRow('legacy-no-contract-version.json');
    const mapped = mapVerifiedRule(legacy);
    expect(mapped.applicability).not.toHaveProperty('applicability_status');
    expect(mapped.applicability).not.toHaveProperty('modifiers');
    expect(mapped.limits).toEqual(legacy.conditions);
    expect(mapped.conditions).toEqual(legacy.conditions);
    expect(mapped.ruleData).toEqual(legacy);
    expect(mapped.ruleData).not.toHaveProperty('approval_method');
  });

  it('writes every contract field to storage unchanged through the push handler', async () => {
    vi.mocked(query).mockResolvedValue({ rows: [] } as never);
    const rule = {
      ...storedRow('unit-limit.json'),
      specialty: ['unknown'],
      applicability_status: 'unknown',
      jurisdiction: 'NY',
      source_publication_date: '2026-01-01',
      effective_date: '2026-02-01',
      expiration_date: '2026-12-31',
      approval_method: 'human',
      human_verified: true,
      verified_by: 'reviewer@example.com',
      severity: 'error',
      remediation_guidance: 'Reduce units to 3 or less.',
      confidence_provenance: { type: 'independent_model', model_id: 'jev', model_version: '2026-10' },
    };
    const response = { status: vi.fn().mockReturnThis(), send: vi.fn() };
    await handler({
      body: { message: { data: Buffer.from(JSON.stringify({ event_type: 'rule_verified', rule })).toString('base64') } },
    } as never, response as never);

    expect(response.status).toHaveBeenCalledWith(204);
    const params = vi.mocked(query).mock.calls[0][1] as unknown[];
    const [, , , , ruleData, , applicability, limits, , validationConfig, , , , start, end] = params;
    expect(ruleData).toEqual(rule);
    // Screen: dropped the applicability placement check (see above); ruleData carries them unchanged.
    expect(limits).toEqual({ max_units_per_day: 3 });
    expect(validationConfig).toMatchObject({ remediation_guidance: 'Reduce units to 3 or less.' });
    expect(start).toBe('2026-02-01');
    expect(end).toBe('2026-12-31');
    const stored = ruleData as Record<string, unknown>;
    expect(stored.confidence_provenance).toEqual({ type: 'independent_model', model_id: 'jev', model_version: '2026-10' });
    expect(stored.severity).toBe('error');
    expect(stored.source_publication_date).toBe('2026-01-01');
  });

  it('maps the publisher rule shape to the validator schema', () => {
    const mapped = mapVerifiedRule({
      id: '11111111-1111-4111-8111-111111111111',
      payer_id: '22222222-2222-4222-8222-222222222222',
      rule_type: 'frequency_limit',
      cpt_codes: ['97110'],
      icd_codes: [],
      modifier_codes: [],
      specialty: ['pt'],
      conditions: { max_units_per_day: 4 },
      actions: { limit: '4 units maximum' },
      rule_summary: 'Maximum 4 units per day',
      confidence_score: 0.95,
      severity: 'error',
      denial_risk: 'high',
      effective_date: '2026-01-01T00:00:00+00:00',
      expiration_date: '2026-12-31',
      violation_message: 'Daily limit exceeded',
      remediation_guidance: 'Reduce units',
    });

    expect(mapped).toMatchObject({
      id: '11111111-1111-4111-8111-111111111111',
      payerId: '22222222-2222-4222-8222-222222222222',
      fieldName: 'cpt_codes',
      category: 'frequency_limits',
      limits: { max_units_per_day: 4 },
      conditions: { max_units_per_day: 4 },
      priorityLevel: 'high',
      aiSummary: 'Maximum 4 units per day',
      effectiveStartDate: '2026-01-01',
      effectiveEndDate: '2026-12-31',
      isActive: true,
    });
    expect(mapped.applicability.cpt_codes).toEqual(['97110']);
    expect(mapped.validationConfig).toEqual({
      actions: { limit: '4 units maximum' },
      violation_message: 'Daily limit exceeded',
      remediation_guidance: 'Reduce units',
    });
  });

  it('rejects a verified rule without a payer identifier', () => {
    expect(() => mapVerifiedRule({
      id: '11111111-1111-4111-8111-111111111111',
      rule_type: 'medical_necessity',
      rule_summary: 'Requires medical necessity',
    })).toThrow('rule.payer_id is required');
  });

  it('parses the Pub/Sub HTTP push body', () => {
    const envelope = {
      event_type: 'rule_verified',
      source_project: 'payer-rules-engine',
      rule: { id: '11111111-1111-4111-8111-111111111111' },
    };

    expect(parsePubSubPushMessage({
      message: {
        data: Buffer.from(JSON.stringify(envelope)).toString('base64'),
        messageId: 'pubsub-message-id',
      },
      subscription: 'projects/claimcode-web-application/subscriptions/verified-payer-rules-to-claimcode',
    })).toEqual({ envelope, messageId: 'pubsub-message-id' });
  });

  it('acknowledges an accepted HTTP push after upserting the rule', async () => {
    const response = {
      status: vi.fn().mockReturnThis(),
      send: vi.fn(),
    };
    const envelope = {
      event_type: 'rule_verified',
      source_project: 'payer-rules-engine',
      rule: {
        id: '11111111-1111-4111-8111-111111111111',
        payer_id: '22222222-2222-4222-8222-222222222222',
        rule_type: 'medical_necessity',
        conditions: {},
        actions: {},
        rule_summary: 'Requires medical necessity',
      },
    };

    await handler({
      body: {
        message: {
          data: Buffer.from(JSON.stringify(envelope)).toString('base64'),
          messageId: 'pubsub-message-id',
        },
      },
    } as never, response as never);

    expect(query).toHaveBeenCalledOnce();
    expect(response.status).toHaveBeenCalledWith(204);
    expect(response.send).toHaveBeenCalledOnce();
  });
});
