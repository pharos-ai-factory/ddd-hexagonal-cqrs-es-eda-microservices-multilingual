import assert from 'node:assert/strict';
import { test } from 'node:test';
import { defineFixture, defineFixtures } from '../generated/http/index.fixtures';

void test('generated fixture callbacks receive the fixture and index', () => {
  const fixtures = defineFixtures([defineFixture('getDrink')]);
  const visits: Array<[string, number, number]> = [];

  fixtures.forEach((...args) => {
    const [fixture, index] = args;
    visits.push([fixture.route, index, args.length]);
  });
  const mapped = fixtures.map((...args) => {
    const [fixture, index] = args;
    return [fixture.route, index, args.length];
  });

  const expected = [['GET /api/v1/menu/drinks/:id', 0, 2]];
  assert.deepEqual(visits, expected);
  assert.deepEqual(mapped, expected);
});
