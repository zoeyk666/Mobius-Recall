"""Project reported Responses usage or legacy flat usage onto receipt fields."""

TIERS=('ttl_30m_tokens','ttl_12h_tokens')
CACHE=('cached_tokens','cache_write_tokens')


def normalize(usage):
    """Keep explicit zeroes and never derive unreported counts from other totals."""
    if not isinstance(usage,dict):
        raise ValueError('usage 需要对象')
    result={}

    def counts(source,keys):
        if not isinstance(source,dict):
            raise ValueError('用量明细需要对象')
        for key in keys:
            if source.get(key) is None:continue
            value=source[key]
            if type(value) is not int or not 0<=value<=100_000_000:
                raise ValueError('用量须为允许范围内的非负整数')
            if key in result and result[key]!=value:
                raise ValueError('用量与明细不一致')
            result[key]=value

    counts(usage,('input_tokens','output_tokens')+CACHE+TIERS)
    details=usage.get('input_tokens_details')
    if details is not None:
        counts(details,CACHE)
        tiers=details.get('cache_write_tokens_details')
        if tiers is not None:counts(tiers,TIERS)

    tier_sum=sum(result[k] for k in TIERS if k in result)
    if 'cache_write_tokens' in result and tier_sum>result['cache_write_tokens']:
        raise ValueError('分档写入量超过缓存写入总量')
    if 'cached_tokens' in result and 'input_tokens' not in result:
        raise ValueError('缓存读入必须包含在输入总数中')
    reported_cache=result.get('cached_tokens',0)+result.get('cache_write_tokens',tier_sum)
    if 'input_tokens' in result and reported_cache>result['input_tokens']:
        raise ValueError('缓存读写量超过输入总数')
    if usage.get('total_tokens') is not None:
        total=usage['total_tokens']
        reported=result.get('input_tokens',reported_cache)+result.get('output_tokens',0)
        if (type(total) is not int or not reported<=total<=200_000_000 or
                ('input_tokens' in result and 'output_tokens' in result and reported!=total)):
            raise ValueError('用量总数与输入输出不一致')
    if usage.get('cost') is not None:
        cost=usage['cost']
        if type(cost) not in (int,float) or not 0<=cost<1e8:
            raise ValueError('费用无效')
        result['cost']=cost
    return result
