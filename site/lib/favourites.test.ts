import { describe, expect, it } from "vitest";
import { favourites } from "./favourites";

const pick = (chosenModel: string, otherModel: string, choice: "left" | "right" | "skip" = "left") => ({
  chosenModel,
  otherModel,
  choice,
});

describe("favourites", () => {
  it("is the model picked most often, ignoring skips", () => {
    const picks = [pick("a", "b"), pick("b", "a", "right"), pick("b", "c"), pick("c", "a", "skip"), pick("c", "b", "skip")];
    expect(favourites(picks)).toEqual({ models: ["b"], count: 2 });
  });

  it("lists every model tied for the top count, in order of first pick", () => {
    const picks = [pick("c", "a"), pick("a", "c"), pick("b", "a"), pick("b", "c", "right"), pick("c", "b")];
    expect(favourites(picks)).toEqual({ models: ["c", "b"], count: 2 });
  });

  it("is null when every matchup was skipped", () => {
    expect(favourites([pick("a", "b", "skip")])).toBeNull();
  });
});
