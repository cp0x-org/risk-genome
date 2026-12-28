# Risk Genome · Aave V4 supplier liquidity

Risk Genome is a risk feed by **cp0x**, the team behind DeFi DNA. These assessments reflect our views. We also maintain an interface for Aave.

**Can Aave V4's Core Hub on Ethereum pay the smallest 99% of USDC supplier addresses in full if they all withdraw at once?**

Prototype v0.3 · 28 December 2026. The two historical snapshots below test whether the cash already in the Hub would cover those requests. Only this condition sets the colour.

| Ethereum observation (UTC) | Addresses retained / total | Highest included balance | Claims of retained group | Cash | Coverage | Immediate gap |
|---|---:|---:|---:|---:|---:|---:|
| [29 Jul 2026 23:59:59](feed-25641938.json) | 552 / 557 | 369,572 | 6,722,146 | 1,084,827 | 16.13% | Red · 5,637,319 |
| [27 Dec 2026 20:38:47](feed-26724102.json) | 1,715 / 1,732 | 1,288,115 | 76,363,862 | 10,631,319 | 13.92% | Red · 65,732,542 |

All amounts in USDC, rounded independently. An individual may receive everything. Some simultaneous requests would have to wait. There is no allocation rule in this calculation, no estimate of a permanent loss and no prediction that these addresses will withdraw together.

**What a supplier controls.** Before placing funds here, separate any payment that cannot wait. A second interface drawing from this same Hub gives no independent liquidity. Once pool cash is exhausted, a supplier cannot decide when borrowers repay. For an actual withdrawal, recheck cash, eligibility, account collateral and the route at execution time. No address or wallet is required to read the feed.

## Who counts

* One positive USDC claim per address in Ethereum Aave V4 Core at the selected block. Include contracts. Count a single address once across Main, Forex and the USDC tokenization contract. Look through the tokenization contract to holders of its transferable shares. Keep treasury claims outside the population. Count direct owners of the claims. Do not infer who controls several wallets or who owns an integrated fund.
* Measure current balances, including accrued interest. A history of deposits by the same address contributes one residual balance. Convert each route's shares to USDC base units independently, round down using [Aave's conversion](https://github.com/aave/aave-v4/blob/2524fe4018a42750300e114f2a8c4355df62a878/src/hub/libraries/SharesMath.sol), then combine. The two virtual amounts are one million base units each. A positive balance of any size counts. The owner indices in the inputs are local to a snapshot.
* Sort those balances in ascending order. With N balances, exclude the last floor(N / 100) and sum all the remaining balances. Identical amounts at the boundary are interchangeable. Fewer than 100 addresses means no exclusions. The retained fraction is at least 99% of **addresses**. The excluded addresses leave their funds in place. No other money enters or leaves the Hub.
* **Green** if cash covers the entire sum including equality. **Red** for a shortfall. Use integers before formatting. Coverage is the smaller of 100% and cash divided by the group's claims, floored to a basis point. The raw figures are in millionths of USDC. The recorded book balance and the cutoff amount are context. Neither drives a second test. The general method allows yellow if a verified intervention restores control and grey for unresolved evidence. This particular cash inequality has two outcomes. A failed or incomplete capture produces no reading.
* We use 1% as a working assumption. Excluding 3% instead retains 541 addresses in July and 1,681 in December. The highest included balances would be 139,255 and 476,990 USDC, respectively. Combined requests would total 4,120,966 and 49,761,744 USDC. This comparison carries no colour.

## Denominator checks

| Observation | Main | Forex | Tokenized | Distinct positive addresses | Below 1 USDC | Retained share of supplier funds |
|---|---:|---:|---:|---:|---:|---:|
| July | 410 | 161 | 10 | 557 | 101 | 71.34% |
| December | 1,534 | 205 | 20 | 1,732 | 383 | 62.78% |

The first three columns count positions on each route. Their sum includes repeat addresses. Small residual deposits and splitting holdings across addresses can change a count-based cutoff. No arbitrary minimum balance has been applied. Balances used as collateral also count. This measures a stress on available cash, even when some holders would have to repay debt before withdrawing. Neither the colour nor coverage represents the fraction of people who are guaranteed to exit.

## Reproduce

Python 3.10+ and the standard library suffice for the two saved inputs. From this directory, run either example.

```sh
python3 -B liquidity.py < input-26724102.json
python3 -B liquidity.py < input-25641938.json
```

The result is JSON. The two `feed-*.json` files are the same output with indentation. A valid result has one colour. The `scenario` object contains the primary quantities. The optional comparison lives in `sensitivity`. The program returns an error on malformed input or unreconciled shares. No data is published by these commands.

To repeat a chain capture use Foundry `cast` and a trusted Ethereum archive RPC configured through `ETH_RPC_URL`. The two block numbers and hashes are pinned to keep the experiment reproducible. The default event query covers up to 80,000 blocks including both endpoints. Set `--log-window` to fit the provider's limit before starting. A small window can require many thousands of requests. For example, on a provider allowing only 100 blocks per query use the following command.

```sh
python3 -B capture.py 26724102 --log-window 100
```

The [address book](https://github.com/aave-dao/aave-address-book/blob/4ae19b95f84b077c28633ca1d0f9a6750a3ea1d4/src/AaveV4Ethereum.sol) identifies the Hub, treasury and wrapper. The Hub identifies the asset and enumerates every attached route. Three routes had user balances, one was the treasury, and three had no added shares. Candidate addresses come from [Supply and LiquidationCall](https://github.com/aave/aave-v4/blob/2524fe4018a42750300e114f2a8c4355df62a878/src/spoke/interfaces/ISpoke.sol) or Transfer recipients starting after block 24,558,867, before the three contracts existed. The final balances come from the block's contract state. An incomplete list of owners cannot pass if it omits any positive share balance. Reconcile shares on each route, then against the Hub. The two original captures also matched per-address asset reads from getUserSuppliedAssets and previewRedeem. The offline calculator relies on its caller for the provenance of a new snapshot.

Run the offline tests from the repository root with `python3 -B -m unittest -v`. They check the calculation, input validation and reproduction of both historical readings.
