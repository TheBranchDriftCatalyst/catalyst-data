/**
 * The spine's UI module entry — ADR-0015 §1, §5. The shell imports THIS FILE and nothing else
 * from here (dependency-cruiser rule R3).
 *
 * The split pays for itself on the spine alone: its UI is eight named views, three
 * inspectors, a state panel and an editor (SPEC §13.2, §13.3; ADR-0007). Co-located in
 * `packages/web/src` that would be ~95% of the shell and the shell would stop being a shell.
 * The second module is not what justifies the structure.
 *
 * WHAT THIS MODULE HONESTLY CONTAINS TODAY: the structure, the typed client, and the
 * provenance types — plus one route that states what the spine can and cannot answer. The
 * domain surface is Milestone C and it is deliberately NOT mocked. A placeholder graph is the
 * one thing the acceptance gate explicitly does not accept, and an unresearched seat must
 * read `unknown`, never vacant (SPEC §6.2).
 */

import { createElement } from "react";
import type { RouteObject } from "react-router";

import type { ModuleHost, WebModule, WebModuleFactory } from "@gov-os/web-contract";

import { spineClient } from "./api/client";
import { ChangeStream } from "./panels/ChangeStream";
import { SpineHome } from "./panels/SpineHome";

export const MODULE_ID = "spine";

/**
 * The factory. Receives everything it needs, so it imports nothing from the shell —
 * which is the property ADR-0015 §5 chose a factory to obtain.
 */
const factory: WebModuleFactory = (host: ModuleHost): WebModule => {
  // Constructed here, once, over `host.fetch`. The client is threaded to components rather
  // than reached for globally, so a component cannot acquire an unauthenticated one.
  const client = spineClient(host);

  // `createElement` rather than JSX, so this entry point stays a `.ts` file — ADR-0015 §4
  // pins the `@gov-os/spine-web` alias to `packages/catalyst-spine/web/src/index.ts`, and
  // renaming it to `.tsx` to gain JSX sugar would silently move the alias target.
  const routes: RouteObject[] = [
    {
      index: true,
      element: createElement(SpineHome, { client, host }),
    },
    {
      // A SIBLING ROUTE rather than a section of the home panel. The change stream
      // answers "what has the spine done", the map answers "what does it know", and the
      // stream owns a websocket whose lifetime should end when the view is left — a
      // socket kept open behind an unrelated screen is one nobody is reading.
      path: "changes",
      element: createElement(ChangeStream, { client, host }),
    },
  ];

  return {
    id: MODULE_ID,
    title: "Institutional map",
    routes,
    // The shell does not render this yet, so each panel links to the other in-page. When
    // the shell grows a nav these are the entries it should use — declared now so the
    // module's route space and its navigation cannot drift apart later.
    navigation: [
      { to: "", label: "Institutional map" },
      { to: "changes", label: "Change stream" },
    ],
  };
};

export default factory;
