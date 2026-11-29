import asyncio
import contextlib
import random
import time
import uuid
from collections import defaultdict, deque
import redis
from . import config

class CircuitOpen(Exception): pass
class RateLimited(Exception): pass
class Busy(Exception): pass

class Controls:
    def __init__(self):
        self.redis = redis.Redis.from_url(config.REDIS_URL, decode_responses=True) if config.REDIS_URL else None
        self.hits = defaultdict(deque)
        self.failures = {}

    def limit(self, key, limit=None):
        limit = limit or config.RATE_LIMIT
        if self.redis:
            script = "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n"
            if self.redis.eval(script, 1, 'rate:' + key) > limit:
                raise RateLimited()
        else:
            q = self.hits[key]
            while q and q[0] < time.monotonic() - 60: q.popleft()
            if len(q) >= limit: raise RateLimited()
            q.append(time.monotonic())

    def check(self, key):
        if self.redis:
            if self.redis.exists('circuit:open:' + key): raise CircuitOpen(key)
            # A single half-open probe after the 30s open window.
            if self.redis.exists('circuit:failed:' + key):
                if not self.redis.set('circuit:probe:' + key, '1', nx=True, ex=30):
                    raise CircuitOpen(key)
        else:
            count, until = self.failures.get(key, (0, 0))
            if count >= 3:
                if until > time.monotonic(): raise CircuitOpen(key)
                self.failures[key] = (count, time.monotonic() + 30)

    def success(self, key):
        if self.redis:
            self.redis.delete('circuit:failed:' + key, 'circuit:probe:' + key)
        else: self.failures.pop(key, None)

    def failed(self, key):
        if self.redis:
            n = self.redis.incr('circuit:failed:' + key)
            self.redis.expire('circuit:failed:' + key, 120)
            if n >= 3: self.redis.set('circuit:open:' + key, '1', ex=30)
        else:
            n = self.failures.get(key, (0, 0))[0] + 1
            self.failures[key] = (n, time.monotonic() + 30 if n >= 3 else 0)

    async def call(self, key, operation, retries=2):
        self.check(key)
        for attempt in range(retries + 1):
            try:
                self.limit('downstream:' + key, 120)
                result = await asyncio.wait_for(operation(), config.TIMEOUT)
                self.success(key)
                return result
            except Exception as exc:
                import httpx
                retryable = isinstance(exc, (TimeoutError, ConnectionError, httpx.TransportError)) or (
                    isinstance(exc, httpx.HTTPStatusError) and
                    (exc.response.status_code == 429 or exc.response.status_code >= 500))
                if not retryable: raise
                if attempt == retries:
                    self.failed(key)
                    raise
                await asyncio.sleep(min(2 ** attempt, 4) + random.random() * .2)

    @contextlib.contextmanager
    def lock(self, ticket_id):
        if not self.redis:
            yield
            return
        key, token = 'lock:' + ticket_id, str(uuid.uuid4())
        if not self.redis.set(key, token, nx=True, ex=config.LEASE_SECONDS): raise Busy(ticket_id)
        try: yield
        finally:
            self.redis.eval("if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) else return 0 end", 1, key, token)

controls = Controls()
