import { NextResponse } from 'next/server';
import { getNetworkContracts, type NetworkId } from '@/config/contracts';
import {
  generateCloudflareWorkerTemplate,
  generateDockerComposeTemplate,
  generateFastApiTemplate,
  generateNextjsMiddlewareTemplate,
  generateWordPressSnippetTemplate,
} from '@/lib/paywall-templates';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const platform = searchParams.get('platform') || 'cloudflare';

  const network = searchParams.get('network') === 'base-mainnet' ? 'base-mainnet' : 'base-sepolia';
  const contracts = getNetworkContracts(network as NetworkId);
  const chainId = contracts.chain.chainId;
  const router = contracts.APayRouter.address;
  const networkFlag = network === 'base-mainnet' ? 'base' : 'base-sepolia';

  // Strict sanitization & validation to prevent code injection into generated scripts
  const rawWallet = searchParams.get('wallet') || '';
  const wallet = /^0x[a-fA-F0-9]{40}$/i.test(rawWallet) ? rawWallet : contracts.EscrowVault.address;

  const rawTargetUrl = (searchParams.get('targetUrl') || '').replace(/[\r\n"'\\]/g, '').trim();
  const targetUrl = /^https?:\/\/[^\s]+$/i.test(rawTargetUrl)
    ? rawTargetUrl
    : 'https://api.yourdomain.com/v1/data';

  const rawPriceUsdc = searchParams.get('priceUsdc') || '';
  const priceUsdc = /^\d+(\.\d+)?$/.test(rawPriceUsdc) ? rawPriceUsdc : '0.001';

  const rawPriceApay = searchParams.get('priceApay') || '';
  const priceApay = /^\d+(\.\d+)?$/.test(rawPriceApay) ? rawPriceApay : '4.0';

  const rawCurrency = (searchParams.get('currency') || 'DUAL').toUpperCase();
  const currency = ['USDC', 'APAY', 'DUAL'].includes(rawCurrency) ? rawCurrency : 'DUAL';

  const params = {
    wallet,
    targetUrl,
    priceUsdc,
    priceApay,
    currency,
    networkFlag,
    chainId,
    router,
  };

  if (platform === 'cloudflare') {
    return new Response(generateCloudflareWorkerTemplate(params), {
      headers: {
        'Content-Type': 'application/javascript; charset=utf-8',
        'Content-Disposition': 'attachment; filename="apay-worker.js"',
      },
    });
  }

  if (platform === 'docker') {
    return new Response(generateDockerComposeTemplate(params), {
      headers: {
        'Content-Type': 'text/yaml; charset=utf-8',
        'Content-Disposition': 'attachment; filename="docker-compose.yml"',
      },
    });
  }

  if (platform === 'nextjs') {
    return new Response(generateNextjsMiddlewareTemplate(params), {
      headers: {
        'Content-Type': 'application/typescript; charset=utf-8',
        'Content-Disposition': 'attachment; filename="middleware.ts"',
      },
    });
  }

  if (platform === 'fastapi') {
    return new Response(generateFastApiTemplate(params), {
      headers: {
        'Content-Type': 'text/x-python; charset=utf-8',
        'Content-Disposition': 'attachment; filename="main.py"',
      },
    });
  }

  if (platform === 'wordpress') {
    return new Response(generateWordPressSnippetTemplate(params), {
      headers: {
        'Content-Type': 'application/x-php; charset=utf-8',
        'Content-Disposition': 'attachment; filename="apay-paywall.php"',
      },
    });
  }

  return NextResponse.json({ error: 'Unsupported platform' }, { status: 400 });
}
