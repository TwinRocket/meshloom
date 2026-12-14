// Everything for one language, built into one file (see the loader in ./index.ts). Keep the
// slices out of any lazy import: each would become its own request at startup.
import base from './locales/fr.json';

export { base };
export const slices = import.meta.glob<Record<string, unknown>>('./locales/slices/*.fr.json', {
  eager: true,
  import: 'default',
});
