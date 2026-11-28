import { redirect } from "next/navigation";

/** The queue became Today's "Needs you" section; old links land there. */
export default function Queue() {
  redirect("/");
}
