# Changelog

## [0.1.3](https://github.com/gigaverse-app/deployment-plan/compare/v0.1.2...v0.1.3) (2026-12-20)


### Bug fixes

* **github:** batch blob reads via GraphQL and share blob cache across PR events ([#11](https://github.com/gigaverse-app/deployment-plan/issues/11)) ([df54020](https://github.com/gigaverse-app/deployment-plan/commit/df54020b8c1d92544ba0a025065a708952c94fb8))

## [0.1.2](https://github.com/gigaverse-app/deployment-plan/compare/v0.1.1...v0.1.2) (2026-11-15)


### Bug fixes

* **github:** cache immutable blobs and retry rate limits ([#9](https://github.com/gigaverse-app/deployment-plan/issues/9)) ([561391d](https://github.com/gigaverse-app/deployment-plan/commit/561391d4e2cae055f2046c2ec456204d58307955))

## [0.1.1](https://github.com/gigaverse-app/deployment-plan/compare/v0.1.0...v0.1.1) (2026-10-23)


### Bug fixes

* **github:** retain base inventory after checkbox edits ([2dc5dc0](https://github.com/gigaverse-app/deployment-plan/commit/2dc5dc0425c5c5dbec4e55aa2f1c4ca0de5d69c8))

## 0.1.0 (2026-10-23)


### Features

* add audited GitHub lifecycle, migration and release workflows ([236f59e](https://github.com/gigaverse-app/deployment-plan/commit/236f59eaddfcdbd3a654c654de715ba55aa2cc9b))
* add durable deployment plans and GitHub integration ([22c26ff](https://github.com/gigaverse-app/deployment-plan/commit/22c26ff07b2408ea7953b77484a6e5f4780c21dc))
* implement persistent deployment plans and legacy extraction ([c59dabe](https://github.com/gigaverse-app/deployment-plan/commit/c59dabef47b9a3beb25ce79422280d78eeb4f57c))


### Bug fixes

* **github:** validate PR heads against their merge base ([58f2ff3](https://github.com/gigaverse-app/deployment-plan/commit/58f2ff3321928aeaf04f1106b4bb986956c93e4f))
* preserve event retries and surface concurrent completion conflicts ([bfdee92](https://github.com/gigaverse-app/deployment-plan/commit/bfdee92cbdc203939e348ae02978c7075ccd3933))
