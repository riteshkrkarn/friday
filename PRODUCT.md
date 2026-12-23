# Product

<!-- impeccable:product-schema 1 -->

## Platform

adaptive

## Users

Primary user: the repository owner, a developer and student using Friday as a personal assistant for daily work and learning. The broader confirmed audience is people who want a personal AI assistant, including developers and users who may operate agents, presets, tools, and local models.

## Product Purpose

Friday aims to make a personal AI assistant practical for everyday work and learning. It builds on Friday and combines chat, agents, tools, memory, connectors, and scheduled workflows with cloud model providers.

## Positioning

Friday is a cloud-first personal AI assistant. Its prototype builds on composable agent primitives and supports local runtimes as an option.

## Operating Context

The user may access Friday through the graphical browser interface or a Tauri desktop application. Common workflows include conversational assistance, configuring data sources and inference providers, selecting agents and presets, running scheduled or continuous tasks, reviewing traces and logs, and managing memory and skills.

The project supports macOS, Linux, WSL2, and native Windows installation, with desktop GUI packages and source-checkout use.

## Capabilities and Constraints

- Personal assistant behavior and workflows must remain usable for chat, agents, tools, memory, schedules, and model configuration.
- Python 3.11-3.13 is the backend runtime range.
- The existing web stack is React 19, TypeScript, Vite, Tailwind CSS, Base UI, Zustand, and Node.js 22+.
- The desktop application uses Tauri alongside the React frontend.
- Apache 2.0 is the project license.
- Friday is in a prototype development state.
- Durable product facts about broader secondary audiences, deployment preferences, and unsupported environments should remain explicitly confirmed rather than assumed.

## Brand Commitments

- Product name: Friday.
- Product focus: a cloud-first personal assistant.
- The user defined this use as a personalized personal assistant.
- Friday branding is under `assets/`; upstream OpenJarvis assets remain available for attribution.
- The landing page and the app share the Friday mark, coastal illustrations, route diagram and typography. See [the design guide](DESIGN.md) and [shared styles](frontend/brand.css).

## Evidence on Hand

- Project overview and positioning: `README.md`
- Friday icon: `assets/Friday_Icon.jpg`; upstream logos and demo reel are also in `assets/`
- Browser UI entry point and routes: `frontend/src/App.tsx`
- The desktop app uses `frontend/src-tauri/` and `frontend/src/`. The capture overlay lives in `desktop/src-tauri/`.
- Package and runtime constraints: `pyproject.toml` and `frontend/package.json`
- No user-provided testimonials, customer claims, or benchmark assertions were introduced by init.

## Product Principles

- Personalization should make the assistant useful to the individual while allowing the user to choose providers.
- Cloud provider availability, cost, and user control should remain explicit product considerations.
- Composable primitives and skills should preserve flexibility for developers and advanced users.
- Desktop, browser, configuration, chat, and agent workflows should feel like one coherent personal AI system.
- Real project capabilities and assets take precedence over invented claims or demonstrations.

