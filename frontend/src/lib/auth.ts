import { createServerClient } from "@supabase/ssr";
import { cookies } from "next/headers";
import { io } from "next/cache";
import { project } from "./config";

export async function authClient(writable = false) {
  if (!project) return null;
  await io();
  const jar = await cookies();
  return createServerClient(project.url, project.key, {
    cookies: {
      getAll: () => jar.getAll(),
      setAll(changes) {
        // Proxy handles refresh during read-only Server Component renders.
        if (!writable) return;
        for (const { name, value, options } of changes) {
          jar.set(name, value, options);
        }
      },
    },
  });
}
