(function () {
  'use strict';

  const ttl = 5 * 60 * 1000;
  let snapshot, loadedAt = 0, pending;

  function validate(value) {
    if (!value || value.schema !== 'market_regime_snapshot' || value.schema_version !== 1 ||
        !value.current || !Array.isArray(value.history)) {
      throw Object.assign(new Error('시장국면 데이터 형식을 확인할 수 없습니다.'), { status: 'schema' });
    }
    return value;
  }

  async function fetchSnapshot() {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch('/api/v1/market-regime/snapshot', {
        credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' },
        signal: controller.signal
      });
      if (!response.ok) throw Object.assign(new Error('시장국면 조회 실패'), { status: response.status });
      if (response.redirected && /login/i.test(response.url || '')) {
        throw Object.assign(new Error('로그인 후 다시 조회해 주세요.'), { status: 401 });
      }
      if (!(response.headers.get('content-type') || '').includes('json')) {
        throw Object.assign(new Error('시장국면 JSON 응답이 아닙니다.'), { status: 'not-json' });
      }
      snapshot = validate(await response.json());
      loadedAt = Date.now();
      return snapshot;
    } catch (error) {
      if (controller.signal.aborted) error.status = 'timeout';
      throw error;
    } finally {
      clearTimeout(timeout);
    }
  }

  function load({ force = false, signal } = {}) {
    if (signal?.aborted) return Promise.reject(new DOMException('조회가 취소되었습니다.', 'AbortError'));
    let result;
    if (!force && snapshot && Date.now() - loadedAt < ttl) result = Promise.resolve(snapshot);
    else {
      if (!pending) pending = fetchSnapshot().finally(() => { pending = null; });
      result = pending;
    }
    // Closing one view must not cancel a request shared with the other view.
    if (!signal) return result;
    return new Promise((resolve, reject) => {
      const abort = () => reject(new DOMException('조회가 취소되었습니다.', 'AbortError'));
      signal.addEventListener('abort', abort, { once: true });
      result.then(resolve, reject).finally(() => signal.removeEventListener('abort', abort));
    });
  }

  window.whatIfMarketRegimeData = { load };
})();
