import { describe, expect, it } from "vitest";
import { build } from "../../src/wallet/giveaway.js";

const create = '{"program_id":"REWArDioXgQJ2fZKkfu9LCLjQfRwYWVVfsvcsR5hoXi","mint":"2AF7CqwieUjUPALL7icuZtL3X7wENdjUjGBMmfV2pump","token_program":"TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb","authority":"GmaDrppBC7P5ARKV8g3djiwP89vz1jLK23V2GBjuAEGB","merkle_root":"47dfbe7fa0962b4e379252f841e5d0bec0bb3632a3478e6754fc2196b8bb7bcb","total_amount":3500042,"clawback_ts":1798000000,"recent_blockhash":"LbUiWL3xVV8hTFYBVdbTNrpDo41NKS6o3LHHuDzjfcY"}';

describe("a giveaway request that names a field twice is refused", () => {
  it("builds an ordinary request and refuses a repeated amount or mint", () => {
    expect(build("create", create)).toBeTypeOf("object");
    for (const bad of [
      create.replace('"total_amount":3500042', '"total_amount":1,"total_amount":3500042'),
      create.replace('"mint":"2AF7', '"\\u006dint":"2AF7'),
      create.replace('"clawback_ts":1798000000', '"clawback_ts":0,"clawback_ts":1798000000'),
    ]) {
      // The escaped spelling alone is one field; pair it with the plain one.
      const input = bad.includes("\\u006dint") ? bad.replace('"token_program"', '"mint":"2AF7CqwieUjUPALL7icuZtL3X7wENdjUjGBMmfV2pump","token_program"') : bad;
      expect(() => build("create", input), input).toThrow(/duplicate field/);
    }
  });
});
