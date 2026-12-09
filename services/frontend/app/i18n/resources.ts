import enBundle from "./bundles/en"
import viBundle from "./bundles/vi"

/** Every translation, by language then namespace; `vi` is the reference for keys. Server and tests only. */
export const resources = { vi: viBundle, en: enBundle }
