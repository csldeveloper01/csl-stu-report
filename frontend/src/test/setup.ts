import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';
import { setAccessToken } from '../api/client';

afterEach(() => {
  cleanup();
  setAccessToken(null);
  try {
    window.sessionStorage.clear();
  } catch {
    // ignore
  }
});
